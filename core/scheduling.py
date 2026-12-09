from datetime import datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from .models import Appointment, StaffProfile, UnavailabilityRequest, WorkingHour


BOOKING_INCREMENT = timedelta(minutes=15)
APPOINTMENT_BUFFER = timedelta(minutes=45)


def employee_is_available(employee, selected_service, starts_at, exclude_pk=None):
    if (
        employee.role != "employee"
        or not employee.user.is_active
        or not employee.user.is_staff
    ):
        return False
    if not employee.services.filter(pk=selected_service.pk).exists():
        return False

    local_start = timezone.localtime(starts_at)
    ends_at = starts_at + timedelta(minutes=selected_service.duration_minutes)
    local_end = timezone.localtime(ends_at)
    if local_end.date() != local_start.date():
        return False
    shift_exists = WorkingHour.objects.filter(
        employee=employee,
        weekday=local_start.weekday(),
        starts_at__lte=local_start.time(),
        ends_at__gte=local_end.time(),
    ).exists()
    if not shift_exists:
        return False

    if UnavailabilityRequest.objects.filter(
        employee=employee,
        status__in=["pending", "approved"],
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    ).exists():
        return False

    appointments = Appointment.objects.filter(
        status__in=["pending", "confirmed"],
        appointment_date__lt=ends_at + APPOINTMENT_BUFFER,
    ).filter(
        Q(assigned_employee=employee) | Q(assigned_employee__isnull=True)
    )
    if exclude_pk is not None:
        appointments = appointments.exclude(pk=exclude_pk)

    return not _appointments_conflict(starts_at, ends_at, appointments)


def _appointments_conflict(starts_at, ends_at, appointments):
    for existing in appointments:
        existing_end = existing.appointment_date + timedelta(
            minutes=existing.service.duration_minutes
        )
        if (
            starts_at < existing_end + APPOINTMENT_BUFFER
            and existing.appointment_date < ends_at + APPOINTMENT_BUFFER
        ):
            return True
    return False


def available_employee_slots(selected_service, day):
    if not selected_service.is_available:
        return []

    employees = list(
        StaffProfile.objects.filter(
            role="employee",
            user__is_staff=True,
            user__is_active=True,
            services=selected_service,
        )
        .select_related("user")
        .order_by("pk")
        .distinct()
    )
    if not employees:
        return []

    shift_start_of_day = timezone.make_aware(datetime.combine(day, datetime.min.time()))
    shift_end_of_day = timezone.make_aware(
        datetime.combine(day + timedelta(days=1), datetime.min.time())
    )
    shifts_by_employee = {}
    for shift in WorkingHour.objects.filter(
        employee__in=employees,
        weekday=day.weekday(),
    ):
        shifts_by_employee.setdefault(shift.employee_id, []).append(shift)

    requests_by_employee = {}
    for request in UnavailabilityRequest.objects.filter(
        employee__in=employees,
        status__in=["pending", "approved"],
        starts_at__lt=shift_end_of_day,
        ends_at__gt=shift_start_of_day,
    ):
        requests_by_employee.setdefault(request.employee_id, []).append(request)

    appointment_query = Appointment.objects.filter(
        status__in=["pending", "confirmed"],
        appointment_date__lt=shift_end_of_day + APPOINTMENT_BUFFER,
    ).filter(
        Q(assigned_employee__in=employees) | Q(assigned_employee__isnull=True)
    )
    appointments_by_employee = {}
    unassigned_appointments = []
    for appointment in appointment_query.select_related("service"):
        if appointment.assigned_employee_id is None:
            unassigned_appointments.append(appointment)
        else:
            appointments_by_employee.setdefault(
                appointment.assigned_employee_id, []
            ).append(appointment)

    slots = {}
    for employee in employees:
        for working_hour in shifts_by_employee.get(employee.pk, []):
            shift_start = timezone.make_aware(
                datetime.combine(day, working_hour.starts_at)
            )
            shift_end = timezone.make_aware(
                datetime.combine(day, working_hour.ends_at)
            )
            minute_offset = (-shift_start.minute) % 15
            if shift_start.second or shift_start.microsecond:
                minute_offset = minute_offset or 15
            slot_start = shift_start.replace(second=0, microsecond=0) + timedelta(
                minutes=minute_offset
            )
            while (
                slot_start + timedelta(minutes=selected_service.duration_minutes)
                <= shift_end
            ):
                slot_end = slot_start + timedelta(
                    minutes=selected_service.duration_minutes
                )
                requests = requests_by_employee.get(employee.pk, [])
                if (
                    slot_start > timezone.now()
                    and not any(
                        request.starts_at < slot_end
                        and request.ends_at > slot_start
                        for request in requests
                    )
                    and not _appointments_conflict(
                        slot_start,
                        slot_end,
                        appointments_by_employee.get(employee.pk, [])
                        + unassigned_appointments,
                    )
                ):
                    slots.setdefault(slot_start, employee)
                slot_start += BOOKING_INCREMENT
    return sorted(slots.items())
