from datetime import datetime, time, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model, login
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.views import LoginView, LogoutView
from django.contrib.auth.decorators import login_required
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.db.models import Count, Q
from django.http import (
    HttpResponseBadRequest,
    HttpResponseForbidden,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from .forms import (
    AppointmentForm,
    CustomerForm,
    CustomerProfileForm,
    CustomerRegistrationForm,
    EmployeeCreateForm,
    EmployeeServicesForm,
    OnlineBookingForm,
    SalonAuthenticationForm,
    ServiceForm,
    UnavailabilityRequestForm,
    WorkingHourForm,
)
from .models import (
    Appointment,
    StaffProfile,
    UnavailabilityRequest,
    WorkingHour,
    customer,
    service,
)
from .scheduling import available_employee_slots


class SalonLoginView(LoginView):
    template_name = "core/login.html"
    authentication_form = SalonAuthenticationForm
    redirect_authenticated_user = True

    def get_success_url(self):
        if self.request.user.is_staff:
            return reverse("home")
        return reverse("customer-dashboard")


class StaffRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = reverse_lazy("login")

    def test_func(self):
        return self.request.user.is_staff


def is_owner(user):
    profile = getattr(user, "staff_profile", None)
    return user.is_authenticated and user.is_staff and (
        user.is_superuser or (profile is not None and profile.role == "owner")
    )


class OwnerRequiredMixin(StaffRequiredMixin):
    def test_func(self):
        return is_owner(self.request.user)


def owner_required(view):
    @wraps(view)
    @login_required(login_url=reverse_lazy("login"))
    def wrapped(request, *args, **kwargs):
        if not is_owner(request.user):
            return HttpResponseForbidden("Owner access is required.")
        return view(request, *args, **kwargs)

    return wrapped


def online_booking(request):
    profile = None
    if request.user.is_authenticated and not request.user.is_staff:
        profile = getattr(request.user, "salon_customer", None)

    if request.method == "POST":
        form = OnlineBookingForm(request.POST, customer_profile=profile)
        if form.is_valid():
            booking_employee = None
            with transaction.atomic():
                selected_service = form.cleaned_data["service"]
                employee_profiles = list(
                    StaffProfile.objects.select_for_update()
                    .filter(
                        role="employee",
                        user__is_staff=True,
                        user__is_active=True,
                        services=selected_service,
                    )
                    .order_by("pk")
                )
                booking_date = timezone.localtime(
                    form.cleaned_data["appointment_date"]
                ).date()
                booking_employee = next(
                    (
                        employee
                        for slot, employee in available_employee_slots(
                            selected_service,
                            booking_date,
                        )
                        if slot == form.cleaned_data["appointment_date"]
                        and employee in employee_profiles
                    ),
                    None,
                )
                if booking_employee is None:
                    form.add_error(
                        "appointment_date",
                        "That time was just booked. Please choose another available time.",
                    )
                else:
                    booking_customer = profile
                    if booking_customer is None:
                        booking_customer = (
                            customer.objects.filter(
                                phone_normalized=form.cleaned_data["phone"],
                                account__isnull=True,
                            )
                            .order_by("pk")
                            .first()
                        )
                        if booking_customer is None:
                            booking_customer = customer.objects.create(
                                name=form.cleaned_data["name"],
                                phone=form.cleaned_data["phone"],
                                email=form.cleaned_data["email"],
                            )

                    Appointment.objects.create(
                        customer=booking_customer,
                        service=selected_service,
                        assigned_employee=booking_employee,
                        appointment_date=form.cleaned_data["appointment_date"],
                        location=form.cleaned_data["location"],
                        home_address=form.cleaned_data["home_address"],
                        maps_url=form.cleaned_data["maps_url"],
                        notes=form.cleaned_data["notes"],
                    )
            if form.errors:
                return render(
                    request,
                    "core/online_booking.html",
                    {"form": form, "customer_profile": profile},
                )
            if profile:
                messages.success(request, "Your appointment request is saved.")
                return redirect("customer-dashboard")
            messages.success(
                request,
                "Your appointment request is saved. The studio will confirm it shortly.",
            )
            return redirect("online-booking")
    else:
        initial = {}
        selected_service = service.objects.filter(
            pk=request.GET.get("service"),
            is_available=True,
        ).first()
        if selected_service:
            initial["service"] = selected_service
        form = OnlineBookingForm(
            customer_profile=profile,
            initial=initial,
        )

    return render(
        request,
        "core/online_booking.html",
        {"form": form, "customer_profile": profile},
    )


def booking_slots(request):
    service_id = request.GET.get("service")
    booking_day = parse_date(request.GET.get("date", ""))
    if not service_id or booking_day is None:
        return HttpResponseBadRequest("Choose a service and date.")
    selected_service = get_object_or_404(service, pk=service_id, is_available=True)
    slots = available_employee_slots(selected_service, booking_day)
    return JsonResponse(
        {
            "slots": [
                {
                    "value": timezone.localtime(slot).strftime("%H:%M"),
                    "label": timezone.localtime(slot).strftime("%-I:%M %p"),
                }
                for slot, _employee in slots
            ]
        }
    )


@owner_required
def employee_list(request):
    employees = (
        StaffProfile.objects.filter(role="employee")
        .select_related("user")
        .prefetch_related("services")
        .order_by("user__username")
    )
    return render(request, "core/employee_list.html", {"employees": employees})


@owner_required
def employee_add(request):
    if request.method == "POST":
        form = EmployeeCreateForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                User = get_user_model()
                employee_user = User.objects.create_user(
                    username=form.cleaned_data["username"],
                    email=form.cleaned_data["email"],
                    password=form.cleaned_data["password1"],
                    is_staff=True,
                )
                employee = StaffProfile.objects.create(
                    user=employee_user,
                    role="employee",
                )
                employee.services.set(form.cleaned_data["services"])
            messages.success(
                request,
                "Employee account created. Add their weekly working hours before accepting bookings.",
            )
            return redirect("employee-edit", pk=employee.pk)
    else:
        form = EmployeeCreateForm()
    return render(
        request,
        "core/employee_form.html",
        {"form": form, "form_title": "Add employee"},
    )


@owner_required
def employee_edit(request, pk):
    employee = get_object_or_404(StaffProfile, pk=pk, role="employee")
    if request.method == "POST":
        form = EmployeeServicesForm(request.POST, instance=employee)
        if form.is_valid():
            form.save()
            messages.success(request, "Employee services updated.")
            return redirect("employees")
    else:
        form = EmployeeServicesForm(instance=employee)
    return render(
        request,
        "core/employee_form.html",
        {
            "form": form,
            "form_title": f"Services for {employee.user.get_username()}",
            "employee": employee,
        },
    )


@login_required(login_url=reverse_lazy("login"))
def working_hours(request):
    if not request.user.is_staff:
        return HttpResponseForbidden("Staff access is required.")
    owner = is_owner(request.user)
    own_profile = getattr(request.user, "staff_profile", None)
    if not owner and (own_profile is None or own_profile.role != "employee"):
        return HttpResponseForbidden("No employee profile is linked to this account.")

    employees = StaffProfile.objects.filter(role="employee").select_related("user")
    requested_employee = request.POST.get("employee") if request.method == "POST" else request.GET.get("employee")
    if owner:
        employee = employees.filter(pk=requested_employee).first() if requested_employee else employees.first()
    else:
        employee = own_profile

    if request.method == "POST":
        if employee is None:
            return HttpResponseForbidden("Select an employee before adding working hours.")
        form = WorkingHourForm(request.POST, employee=employee)
        if form.is_valid():
            form.save()
            messages.success(request, "Weekly working hours added.")
            return redirect(f"{reverse('working-hours')}?employee={employee.pk}")
    else:
        form = WorkingHourForm(employee=employee) if employee else None

    working_hours_list = (
        employee.working_hours.all()
        if employee is not None
        else WorkingHour.objects.none()
    )
    return render(
        request,
        "core/working_hours.html",
        {
            "employees": employees,
            "employee": employee,
            "working_hours": working_hours_list,
            "form": form,
            "is_owner": owner,
        },
    )


@login_required(login_url=reverse_lazy("login"))
@require_POST
def delete_working_hour(request, pk):
    if not request.user.is_staff:
        return HttpResponseForbidden("Staff access is required.")
    working_hour = get_object_or_404(
        WorkingHour.objects.select_related("employee__user"),
        pk=pk,
    )
    owner = is_owner(request.user)
    if not owner and working_hour.employee.user_id != request.user.pk:
        return HttpResponseForbidden("You can only change your own working hours.")
    if not owner and working_hour.employee.role != "employee":
        return HttpResponseForbidden("Employee access is required.")

    active_appointments = Appointment.objects.filter(
        assigned_employee=working_hour.employee,
        status__in=["pending", "confirmed"],
        appointment_date__gte=timezone.now(),
    ).select_related("service")
    for appointment in active_appointments:
        local_start = timezone.localtime(appointment.appointment_date)
        local_end = timezone.localtime(
            appointment.appointment_date
            + timedelta(minutes=appointment.service.duration_minutes)
        )
        if (
            local_start.weekday() == working_hour.weekday
            and working_hour.starts_at <= local_start.time()
            and local_end.time() <= working_hour.ends_at
        ):
            other_shift_covers = (
                working_hour.employee.working_hours.exclude(pk=working_hour.pk)
                .filter(
                    weekday=working_hour.weekday,
                    starts_at__lte=local_start.time(),
                    ends_at__gte=local_end.time(),
                )
                .exists()
            )
            if not other_shift_covers:
                messages.error(
                    request,
                    "This shift covers an active appointment. Reassign or cancel that appointment first.",
                )
                return redirect(
                    f"{reverse('working-hours')}?employee={working_hour.employee_id}"
                )
    employee_id = working_hour.employee_id
    working_hour.delete()
    messages.success(request, "Weekly working hours removed.")
    return redirect(f"{reverse('working-hours')}?employee={employee_id}")


@login_required(login_url=reverse_lazy("login"))
def unavailability(request):
    if not request.user.is_staff:
        return HttpResponseForbidden("Staff access is required.")
    owner = is_owner(request.user)
    own_profile = getattr(request.user, "staff_profile", None)
    if owner:
        requests = UnavailabilityRequest.objects.select_related(
            "employee__user"
        ).order_by("status", "starts_at")
        form = None
    else:
        if own_profile is None or own_profile.role != "employee":
            return HttpResponseForbidden(
                "No employee profile is linked to this account."
            )
        requests = own_profile.unavailability_requests.all()
        if request.method == "POST":
            form = UnavailabilityRequestForm(request.POST, employee=own_profile)
            if form.is_valid():
                request_item = form.save(commit=False)
                request_item.employee = own_profile
                request_item.save()
                messages.success(
                    request,
                    "Unavailability request sent to the owner for approval.",
                )
                return redirect("unavailability")
        else:
            form = UnavailabilityRequestForm(employee=own_profile)
    return render(
        request,
        "core/unavailability.html",
        {
            "requests": requests,
            "form": form,
            "is_owner": owner,
        },
    )


@owner_required
@require_POST
def review_unavailability(request, pk):
    request_item = get_object_or_404(
        UnavailabilityRequest.objects.select_related("employee__user"),
        pk=pk,
        status="pending",
    )
    action = request.POST.get("action")
    if action == "approve":
        with transaction.atomic():
            StaffProfile.objects.select_for_update().get(
                pk=request_item.employee_id
            )
            if request_item.ends_at <= timezone.now():
                messages.error(
                    request,
                    "This unavailability period has already ended.",
                )
                return redirect("unavailability")
            appointments = Appointment.objects.filter(
                Q(assigned_employee=request_item.employee)
                | Q(assigned_employee__isnull=True),
                status__in=["pending", "confirmed"],
                appointment_date__lt=request_item.ends_at,
            ).select_related("service")
            overlapping_appointment = next(
                (
                    appointment
                    for appointment in appointments
                    if appointment.appointment_date
                    + timedelta(minutes=appointment.service.duration_minutes)
                    > request_item.starts_at
                ),
                None,
            )
            if overlapping_appointment is not None:
                messages.error(
                    request,
                    "This request overlaps an active appointment. Reassign or cancel the appointment before approving time off.",
                )
                return redirect("unavailability")
            request_item.status = "approved"
    elif action == "decline":
        request_item.status = "declined"
    else:
        messages.error(request, "Choose approve or decline.")
        return redirect("unavailability")
    request_item.reviewed_at = timezone.now()
    request_item.save(update_fields=["status", "reviewed_at"])
    messages.success(request, f"Unavailability request {request_item.get_status_display().lower()}.")
    return redirect("unavailability")


@login_required(login_url=reverse_lazy("login"))
def weekly_calendar(request):
    if not request.user.is_staff:
        return HttpResponseForbidden("Staff access is required.")
    week_date = parse_date(request.GET.get("week", "")) or timezone.localdate()
    week_start = week_date - timedelta(days=week_date.weekday())
    week_end = week_start + timedelta(days=7)
    start_datetime = timezone.make_aware(datetime.combine(week_start, time.min))
    end_datetime = timezone.make_aware(datetime.combine(week_end, time.min))
    appointments = list(
        Appointment.objects.filter(
            appointment_date__gte=start_datetime,
            appointment_date__lt=end_datetime,
        )
        .exclude(status="cancelled")
        .select_related("customer", "service", "assigned_employee__user")
        .order_by("appointment_date")
    )
    days = []
    for day_offset in range(7):
        day = week_start + timedelta(days=day_offset)
        days.append(
            {
                "date": day,
                "appointments": [
                    appointment
                    for appointment in appointments
                    if timezone.localtime(appointment.appointment_date).date() == day
                ],
            }
        )
    return render(
        request,
        "core/calendar.html",
        {
            "days": days,
            "week_start": week_start,
            "week_end": week_end - timedelta(days=1),
            "previous_week": week_start - timedelta(days=7),
            "next_week": week_start + timedelta(days=7),
            "is_owner": is_owner(request.user),
        },
    )


def customer_registration(request):
    if request.user.is_authenticated:
        if request.user.is_staff:
            return redirect("home")
        return redirect("customer-dashboard")

    if request.method == "POST":
        form = CustomerRegistrationForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                User = get_user_model()
                email = form.cleaned_data["email"]
                account = User.objects.create_user(
                    username=email,
                    email=email,
                    password=form.cleaned_data["password1"],
                )
                customer.objects.create(
                    account=account,
                    name=form.cleaned_data["name"],
                    phone=form.cleaned_data["phone"],
                    email=email,
                )
            login(request, account, backend="django.contrib.auth.backends.ModelBackend")
            return redirect("customer-dashboard")
    else:
        form = CustomerRegistrationForm()

    return render(request, "core/register.html", {"form": form})


@login_required(login_url=reverse_lazy("login"))
def customer_dashboard(request):
    if request.user.is_staff:
        return redirect("home")
    profile = getattr(request.user, "salon_customer", None)
    if profile is None:
        return HttpResponseForbidden("No customer profile is linked to this account.")

    now = timezone.now()
    appointments = profile.appointments.select_related("service").order_by(
        "-appointment_date"
    )
    upcoming_appointments = appointments.filter(
        appointment_date__gte=now
    ).exclude(status="cancelled")
    appointment_history = appointments.filter(
        Q(appointment_date__lt=now) | Q(status__in=["completed", "cancelled"])
    )
    completed_visits = appointments.filter(status="completed").count()
    return render(
        request,
        "core/customer_dashboard.html",
        {
            "profile": profile,
            "upcoming_appointments": upcoming_appointments,
            "appointment_history": appointment_history,
            "completed_visits": completed_visits,
            "booking_count": appointments.count(),
            "services": service.objects.filter(is_available=True).order_by("name"),
        },
    )


@login_required(login_url=reverse_lazy("login"))
def customer_profile(request):
    if request.user.is_staff:
        return redirect("home")
    profile = getattr(request.user, "salon_customer", None)
    if profile is None:
        return HttpResponseForbidden("No customer profile is linked to this account.")

    if request.method == "POST":
        form = CustomerProfileForm(
            request.POST,
            instance=profile,
            account=request.user,
        )
        if form.is_valid():
            with transaction.atomic():
                form.save()
            messages.success(request, "Your profile has been updated.")
            return redirect("customer-dashboard")
    else:
        form = CustomerProfileForm(instance=profile, account=request.user)

    return render(
        request,
        "core/customer_profile.html",
        {"form": form, "profile": profile},
    )


@login_required(login_url=reverse_lazy("login"))
@require_POST
def request_cancellation(request, pk):
    if request.user.is_staff:
        return HttpResponseForbidden("This action is for customers.")
    profile = getattr(request.user, "salon_customer", None)
    if profile is None:
        return HttpResponseForbidden("No customer profile is linked to this account.")

    appointment = profile.appointments.filter(
        pk=pk,
        status__in=["pending", "confirmed"],
        appointment_date__gt=timezone.now(),
    ).first()
    if appointment is None:
        messages.error(request, "That appointment can no longer be cancelled.")
    elif appointment.cancellation_requested:
        messages.info(request, "A cancellation request is already pending.")
    else:
        appointment.cancellation_requested = True
        appointment.save(update_fields=["cancellation_requested"])
        messages.success(
            request,
            "Cancellation requested. The studio will update your appointment status.",
        )
    return redirect("customer-dashboard")


def service_catalog(request):
    services = service.objects.filter(is_available=True).order_by("name")
    return render(request, "core/service_catalog.html", {"services": services})


@staff_member_required(login_url="/login/")
@require_POST
def update_appointment_action(request, pk):
    appointment = get_object_or_404(
        Appointment.objects.select_related("assigned_employee__user"),
        pk=pk,
    )
    if not is_owner(request.user) and (
        appointment.assigned_employee is None
        or appointment.assigned_employee.user_id != request.user.pk
    ):
        return HttpResponseForbidden(
            "Employees can only update appointments assigned to them."
        )
    action = request.POST.get("action")
    if not is_owner(request.user) and action != "confirm":
        return HttpResponseForbidden(
            "Employees may confirm their assigned appointments; an owner handles other actions."
        )
    if action in ["confirm", "keep"] and appointment.assigned_employee is None:
        messages.error(
            request,
            "Assign an employee before confirming this appointment.",
        )
        return redirect("appointments")
    if action == "confirm" and appointment.status == "pending":
        appointment.status = "confirmed"
        message = "Appointment confirmed."
    elif action == "cancel" and appointment.status in ["pending", "confirmed"]:
        appointment.status = "cancelled"
        appointment.cancellation_requested = False
        message = "Appointment cancelled."
    elif action == "keep" and appointment.cancellation_requested:
        appointment.status = "confirmed"
        appointment.cancellation_requested = False
        message = "Appointment kept and confirmed."
    else:
        messages.error(request, "That appointment action is no longer available.")
        return redirect("appointments")
    appointment.save(update_fields=["status", "cancellation_requested"])
    messages.success(request, message)
    return redirect("appointments")


@staff_member_required(login_url="/login/")
def home(request):
    owner = is_owner(request.user)
    today = timezone.localdate()
    appointments_today = Appointment.objects.filter(appointment_date__date=today)
    upcoming_appointments = (
        Appointment.objects.filter(appointment_date__gte=timezone.now())
        .exclude(status="cancelled")
        .select_related("customer", "service", "assigned_employee__user")
        .order_by("appointment_date")[:5]
    )
    services = service.objects.filter(is_available=True).annotate(
        appointment_count=Count("appointments")
    )
    pending_bookings = (
        Appointment.objects.filter(
            Q(status="pending") | Q(cancellation_requested=True)
        )
        .select_related("customer", "service", "assigned_employee__user")
        .order_by("appointment_date")[:8]
    )

    return render(
        request,
        "core/home.html",
        {
            "appointments_today": appointments_today.count(),
            "customers_today": (
                appointments_today.values("customer_id").distinct().count()
                if owner
                else None
            ),
            "pending_appointments": Appointment.objects.filter(
                status="pending"
            ).count(),
            "cancellation_requests": Appointment.objects.filter(
                cancellation_requested=True
            ).count(),
            "customer_count": customer.objects.count() if owner else None,
            "pending_bookings": pending_bookings,
            "service_count": service.objects.filter(is_available=True).count(),
            "upcoming_appointments": upcoming_appointments,
            "services": (
                services.order_by("-appointment_count", "name")[:4]
                if owner
                else []
            ),
            "today": today,
            "is_owner": owner,
        },
    )


class SalonFormContextMixin(OwnerRequiredMixin):
    form_title = ""
    cancel_route = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            form_title=self.form_title,
            cancel_url=reverse(self.cancel_route),
        )
        return context


class CustomerListView(OwnerRequiredMixin, ListView):
    model = customer
    template_name = "core/customer_list.html"
    context_object_name = "customers"
    queryset = customer.objects.annotate(
        appointment_count=Count("appointments")
    ).order_by("name")


class CustomerCreateView(
    SalonFormContextMixin, SuccessMessageMixin, CreateView
):
    model = customer
    form_class = CustomerForm
    template_name = "core/form.html"
    success_url = reverse_lazy("customers")
    success_message = "Customer added."
    form_title = "Add customer"
    cancel_route = "customers"


class CustomerUpdateView(
    SalonFormContextMixin, SuccessMessageMixin, UpdateView
):
    model = customer
    form_class = CustomerForm
    template_name = "core/form.html"
    success_url = reverse_lazy("customers")
    success_message = "Customer updated."
    form_title = "Edit customer"
    cancel_route = "customers"


class CustomerDeleteView(OwnerRequiredMixin, DeleteView):
    model = customer
    template_name = "core/confirm_delete.html"
    success_url = reverse_lazy("customers")

    def form_valid(self, form):
        messages.success(self.request, "Customer deleted.")
        return super().form_valid(form)

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        if self.object.appointments.exists():
            messages.error(
                request,
                "Delete this customer's appointments before deleting the customer.",
            )
            return HttpResponseRedirect(self.get_success_url())
        return super().post(request, *args, **kwargs)


class ServiceListView(OwnerRequiredMixin, ListView):
    model = service
    template_name = "core/service_list.html"
    context_object_name = "services"
    queryset = service.objects.order_by("name")


class ServiceCreateView(SalonFormContextMixin, SuccessMessageMixin, CreateView):
    model = service
    form_class = ServiceForm
    template_name = "core/form.html"
    success_url = reverse_lazy("services")
    success_message = "Service added."
    form_title = "Add service"
    cancel_route = "services"


class ServiceUpdateView(SalonFormContextMixin, SuccessMessageMixin, UpdateView):
    model = service
    form_class = ServiceForm
    template_name = "core/form.html"
    success_url = reverse_lazy("services")
    success_message = "Service updated."
    form_title = "Edit service"
    cancel_route = "services"


class ServiceDeleteView(OwnerRequiredMixin, DeleteView):
    model = service
    template_name = "core/confirm_delete.html"
    success_url = reverse_lazy("services")

    def form_valid(self, form):
        messages.success(self.request, "Service deleted.")
        return super().form_valid(form)

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        if self.object.appointments.exists():
            messages.error(
                request,
                "This service is used by appointments and cannot be deleted.",
            )
            return HttpResponseRedirect(self.get_success_url())
        return super().post(request, *args, **kwargs)


class AppointmentListView(StaffRequiredMixin, ListView):
    model = Appointment
    template_name = "core/appointment_list.html"
    context_object_name = "appointments"
    queryset = Appointment.objects.select_related(
        "customer", "service", "assigned_employee__user"
    ).order_by("-appointment_date")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_owner"] = is_owner(self.request.user)
        return context


class AppointmentCreateView(
    SalonFormContextMixin, SuccessMessageMixin, CreateView
):
    model = Appointment
    form_class = AppointmentForm
    template_name = "core/form.html"
    success_url = reverse_lazy("appointments")
    success_message = "Appointment booked."
    form_title = "Book appointment"
    cancel_route = "appointments"


class AppointmentUpdateView(
    SalonFormContextMixin, SuccessMessageMixin, UpdateView
):
    model = Appointment
    form_class = AppointmentForm
    template_name = "core/form.html"
    success_url = reverse_lazy("appointments")
    success_message = "Appointment updated."
    form_title = "Edit appointment"
    cancel_route = "appointments"


class AppointmentDeleteView(OwnerRequiredMixin, DeleteView):
    model = Appointment
    template_name = "core/confirm_delete.html"
    success_url = reverse_lazy("appointments")

    def form_valid(self, form):
        messages.success(self.request, "Appointment deleted.")
        return super().form_valid(form)
