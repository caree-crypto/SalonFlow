from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (
    Appointment,
    StaffProfile,
    UnavailabilityRequest,
    WorkingHour,
    customer,
    service,
)


def future_booking_datetime(days=1, hour=10, minute=0):
    booking_day = timezone.localdate() + timedelta(days=days)
    return timezone.make_aware(
        datetime.combine(booking_day, time(hour, minute))
    )


class SalonManagementTests(TestCase):
    def setUp(self):
        self.customer = customer.objects.create(
            name="Amina K.", phone="0712345678", email="amina@example.com"
        )
        self.service = service.objects.create(
            name="Manicure",
            description="Classic manicure",
            price=Decimal("800.00"),
            duration=1,
            duration_unit="hours",
        )
        self.staff = get_user_model().objects.create_user(
            username="staff",
            password="test-password",
            is_staff=True,
        )
        self.owner_profile = StaffProfile.objects.create(
            user=self.staff,
            role="owner",
        )
        self.employee_user = get_user_model().objects.create_user(
            username="employee",
            password="employee-password",
            is_staff=True,
        )
        self.employee = StaffProfile.objects.create(
            user=self.employee_user,
            role="employee",
        )
        self.employee.services.add(self.service)
        WorkingHour.objects.bulk_create(
            [
                WorkingHour(
                    employee=self.employee,
                    weekday=weekday,
                    starts_at=time(0),
                    ends_at=time(23, 59),
                )
                for weekday in range(7)
            ]
        )
        self.client.force_login(self.staff)

    def appointment_form_data(self, **overrides):
        data = {
            "customer": self.customer.pk,
            "service": self.service.pk,
            "assigned_employee": self.employee.pk,
            "appointment_date": timezone.localtime(
                future_booking_datetime()
            ).strftime("%Y-%m-%dT%H:%M"),
            "location": "salon",
            "home_address": "",
            "maps_url": "",
            "status": "pending",
            "notes": "",
        }
        data.update(overrides)
        return data

    def test_management_lists_forms_and_delete_confirmations_render(self):
        appointment = Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            appointment_date=timezone.now() + timedelta(days=1),
        )
        pages = [
            reverse("customers"),
            reverse("services"),
            reverse("appointments"),
            reverse("online-booking"),
            reverse("service-catalog"),
            reverse("weekly-calendar"),
            reverse("working-hours"),
            reverse("unavailability"),
            reverse("employees"),
            reverse("employee-add"),
            reverse("customer-add"),
            reverse("service-add"),
            reverse("appointment-add"),
            reverse("customer-edit", args=[self.customer.pk]),
            reverse("service-edit", args=[self.service.pk]),
            reverse("appointment-edit", args=[appointment.pk]),
            reverse("employee-edit", args=[self.employee.pk]),
            reverse("customer-delete", args=[self.customer.pk]),
            reverse("service-delete", args=[self.service.pk]),
            reverse("appointment-delete", args=[appointment.pk]),
        ]

        for page in pages:
            with self.subTest(page=page):
                self.assertEqual(self.client.get(page).status_code, 200)

    def test_dashboard_uses_saved_records(self):
        today = timezone.localdate()
        today_at_noon = timezone.make_aware(
            datetime.combine(today, time(12))
        )
        Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            appointment_date=today_at_noon,
            status="pending",
        )

        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["appointments_today"], 1)
        self.assertEqual(response.context["customers_today"], 1)
        self.assertEqual(response.context["pending_appointments"], 1)
        self.assertIn("pending_bookings", response.context)
        self.assertEqual(response.context["customer_count"], 1)
        self.assertContains(response, "Manicure")
        self.assertNotContains(response, "Demo data")

    def test_customer_can_be_created_updated_and_deleted(self):
        response = self.client.post(
            reverse("customer-add"),
            {"name": "Grace N.", "phone": "0700000000", "email": ""},
        )
        self.assertRedirects(response, reverse("customers"))
        new_customer = customer.objects.get(name="Grace N.")

        response = self.client.post(
            reverse("customer-edit", args=[new_customer.pk]),
            {"name": "Grace W.", "phone": "0700000000", "email": ""},
        )
        self.assertRedirects(response, reverse("customers"))
        new_customer.refresh_from_db()
        self.assertEqual(new_customer.name, "Grace W.")

        response = self.client.post(
            reverse("customer-delete", args=[new_customer.pk])
        )
        self.assertRedirects(response, reverse("customers"))
        self.assertFalse(customer.objects.filter(pk=new_customer.pk).exists())

    def test_service_can_be_created_updated_and_deleted(self):
        response = self.client.post(
            reverse("service-add"),
            {
                "name": "Facial",
                "description": "",
                "price": "1200.00",
                "duration": 30,
                "duration_unit": "minutes",
                "is_available": "on",
            },
        )
        self.assertRedirects(response, reverse("services"))
        new_service = service.objects.get(name="Facial")
        self.assertEqual(new_service.duration, 30)
        self.assertEqual(new_service.duration_unit, "minutes")

        response = self.client.post(
            reverse("service-edit", args=[new_service.pk]),
            {
                "name": "Facial treatment",
                "description": "",
                "price": "1500.00",
                "duration": 2,
                "duration_unit": "hours",
                "is_available": "on",
            },
        )
        self.assertRedirects(response, reverse("services"))
        new_service.refresh_from_db()
        self.assertEqual(new_service.name, "Facial treatment")
        self.assertEqual(new_service.duration, 2)
        self.assertEqual(new_service.duration_unit, "hours")

        response = self.client.post(reverse("service-delete", args=[new_service.pk]))
        self.assertRedirects(response, reverse("services"))
        self.assertFalse(service.objects.filter(pk=new_service.pk).exists())

    def test_service_duration_is_displayed_with_correct_unit_and_pluralization(self):
        self.service.duration = 30
        self.service.duration_unit = "minutes"
        self.service.save()
        service.objects.create(
            name="Blow dry",
            price=Decimal("500.00"),
            duration=25,
            duration_unit="hours",
        )
        service.objects.create(
            name="Trim",
            price=Decimal("300.00"),
            duration=1,
            duration_unit="hours",
        )

        response = self.client.get(reverse("services"))

        self.assertContains(response, "30 minutes")
        self.assertContains(response, "25 hours")
        self.assertContains(response, "1 hour")

    def test_appointment_can_be_created_updated_and_deleted(self):
        response = self.client.post(
            reverse("appointment-add"), self.appointment_form_data()
        )
        self.assertRedirects(response, reverse("appointments"))
        appointment = Appointment.objects.get()

        response = self.client.post(
            reverse("appointment-edit", args=[appointment.pk]),
            self.appointment_form_data(status="confirmed", notes="First visit"),
        )
        self.assertRedirects(response, reverse("appointments"))
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, "confirmed")
        self.assertEqual(appointment.notes, "First visit")

        response = self.client.post(
            reverse("appointment-delete", args=[appointment.pk])
        )
        self.assertRedirects(response, reverse("appointments"))
        self.assertFalse(Appointment.objects.filter(pk=appointment.pk).exists())

    def test_staff_respects_45_minute_appointment_changeover(self):
        appointment_start = future_booking_datetime()
        Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            assigned_employee=self.employee,
            appointment_date=appointment_start,
            status="confirmed",
        )

        overlapping_response = self.client.post(
            reverse("appointment-add"),
            self.appointment_form_data(
                appointment_date=(appointment_start + timedelta(minutes=30)).strftime(
                    "%Y-%m-%dT%H:%M"
                )
            ),
        )

        self.assertEqual(overlapping_response.status_code, 200)
        self.assertContains(overlapping_response, "45-minute changeover")
        self.assertEqual(Appointment.objects.count(), 1)

        back_to_back_response = self.client.post(
            reverse("appointment-add"),
            self.appointment_form_data(
                appointment_date=(
                    appointment_start + timedelta(hours=1, minutes=45)
                ).strftime("%Y-%m-%dT%H:%M")
            ),
        )

        self.assertRedirects(back_to_back_response, reverse("appointments"))
        self.assertEqual(Appointment.objects.count(), 2)

    def test_online_booking_respects_minute_durations_and_cancelled_slots(self):
        self.client.logout()
        self.service.duration = 30
        self.service.duration_unit = "minutes"
        self.service.save()
        appointment_start = future_booking_datetime()
        existing_appointment = Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            assigned_employee=self.employee,
            appointment_date=appointment_start,
            status="confirmed",
        )
        booking_data = {
            "name": "Grace N.",
            "phone": "0700000000",
            "email": "",
            "service": self.service.pk,
            "appointment_date": (
                appointment_start + timedelta(minutes=15)
            ).strftime("%Y-%m-%dT%H:%M"),
            "location": "salon",
            "home_address": "",
            "notes": "",
        }

        overlapping_response = self.client.post(
            reverse("online-booking"), booking_data
        )

        self.assertEqual(overlapping_response.status_code, 200)
        self.assertContains(overlapping_response, "No employee is available")
        self.assertEqual(Appointment.objects.count(), 1)

        existing_appointment.status = "cancelled"
        existing_appointment.save(update_fields=["status"])
        available_response = self.client.post(
            reverse("online-booking"), booking_data
        )

        self.assertRedirects(available_response, reverse("online-booking"))
        self.assertEqual(Appointment.objects.count(), 2)

    def test_customer_slots_include_service_time_and_45_minute_changeover(self):
        appointment_start = future_booking_datetime()
        Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            assigned_employee=self.employee,
            appointment_date=appointment_start,
            status="confirmed",
        )

        response = self.client.get(
            reverse("booking-slots"),
            {
                "service": self.service.pk,
                "date": appointment_start.date().isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        slots = {slot["value"] for slot in response.json()["slots"]}
        self.assertIn("08:15", slots)
        self.assertNotIn("09:00", slots)
        self.assertNotIn("11:30", slots)
        self.assertIn("11:45", slots)

        booking_response = self.client.post(
            reverse("online-booking"),
            {
                "name": "Grace N.",
                "phone": "0700000000",
                "email": "",
                "service": self.service.pk,
                "appointment_date": timezone.localtime(
                    appointment_start + timedelta(hours=1, minutes=45)
                ).strftime("%Y-%m-%dT%H:%M"),
                "location": "salon",
                "home_address": "",
                "notes": "",
            },
        )

        self.assertRedirects(booking_response, reverse("online-booking"))
        self.assertEqual(
            Appointment.objects.order_by("-pk").first().assigned_employee_id,
            self.employee.pk,
        )

    def test_employee_service_qualification_controls_customer_slots(self):
        self.employee.services.clear()

        response = self.client.get(
            reverse("booking-slots"),
            {
                "service": self.service.pk,
                "date": future_booking_datetime().date().isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["slots"], [])

    def test_employee_time_off_requires_owner_approval_and_blocks_slots(self):
        self.client.force_login(self.employee_user)
        starts_at = future_booking_datetime(days=2)
        ends_at = starts_at + timedelta(hours=2)
        response = self.client.post(
            reverse("unavailability"),
            {
                "starts_at": timezone.localtime(starts_at).strftime(
                    "%Y-%m-%dT%H:%M"
                ),
                "ends_at": timezone.localtime(ends_at).strftime("%Y-%m-%dT%H:%M"),
                "reason": "Sick leave",
            },
        )

        self.assertRedirects(response, reverse("unavailability"))
        request_item = UnavailabilityRequest.objects.get(employee=self.employee)
        self.assertEqual(request_item.status, "pending")
        slots_response = self.client.get(
            reverse("booking-slots"),
            {
                "service": self.service.pk,
                "date": starts_at.date().isoformat(),
            },
        )
        slots = {slot["value"] for slot in slots_response.json()["slots"]}
        self.assertNotIn("10:00", slots)
        self.assertNotIn("11:00", slots)

        self.client.force_login(self.staff)
        approval_response = self.client.post(
            reverse("unavailability-review", args=[request_item.pk]),
            {"action": "approve"},
        )

        self.assertRedirects(approval_response, reverse("unavailability"))
        request_item.refresh_from_db()
        self.assertEqual(request_item.status, "approved")

    def test_owner_cannot_approve_time_off_over_active_appointment(self):
        appointment_start = future_booking_datetime(days=2)
        Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            assigned_employee=self.employee,
            appointment_date=appointment_start,
            status="confirmed",
        )
        request_item = UnavailabilityRequest.objects.create(
            employee=self.employee,
            starts_at=appointment_start,
            ends_at=appointment_start + timedelta(hours=2),
            reason="Sick leave",
        )

        response = self.client.post(
            reverse("unavailability-review", args=[request_item.pk]),
            {"action": "approve"},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        request_item.refresh_from_db()
        self.assertEqual(request_item.status, "pending")
        self.assertContains(response, "Reassign or cancel the appointment")

    def test_employee_permissions_and_shared_week_calendar(self):
        appointment = Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            assigned_employee=self.employee,
            appointment_date=future_booking_datetime(),
            status="pending",
        )
        other_employee_user = get_user_model().objects.create_user(
            username="other-employee",
            password="employee-password",
            is_staff=True,
        )
        other_employee = StaffProfile.objects.create(
            user=other_employee_user,
            role="employee",
        )
        another_appointment = Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            assigned_employee=other_employee,
            appointment_date=future_booking_datetime(days=2),
            status="pending",
        )
        self.client.force_login(self.employee_user)

        home_response = self.client.get(reverse("home"))
        self.assertEqual(home_response.status_code, 200)
        self.assertContains(home_response, "Working hours")
        self.assertNotContains(home_response, "Manage services")
        self.assertEqual(self.client.get(reverse("weekly-calendar")).status_code, 200)
        self.assertContains(self.client.get(reverse("weekly-calendar")), "Manicure")
        self.assertEqual(self.client.get(reverse("appointments")).status_code, 200)
        self.assertEqual(self.client.get(reverse("working-hours")).status_code, 200)
        self.assertEqual(self.client.get(reverse("unavailability")).status_code, 200)
        self.assertEqual(self.client.get(reverse("customers")).status_code, 403)
        self.assertEqual(self.client.get(reverse("customer-add")).status_code, 403)
        self.assertEqual(self.client.get(reverse("services")).status_code, 403)
        self.assertEqual(self.client.get(reverse("service-add")).status_code, 403)
        self.assertEqual(self.client.get(reverse("employees")).status_code, 403)
        self.assertEqual(self.client.get(reverse("appointment-add")).status_code, 403)
        self.assertEqual(
            self.client.post(
                reverse("appointment-action", args=[appointment.pk]),
                {"action": "confirm"},
            ).status_code,
            302,
        )
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, "confirmed")
        forbidden_action = self.client.post(
            reverse("appointment-action", args=[another_appointment.pk]),
            {"action": "confirm"},
        )
        self.assertEqual(forbidden_action.status_code, 403)

    def test_owner_can_create_employee_with_service_qualifications(self):
        response = self.client.post(
            reverse("employee-add"),
            {
                "username": "new-employee",
                "email": "new-employee@example.com",
                "password1": "A-very-unique-staff-password-938!",
                "password2": "A-very-unique-staff-password-938!",
                "services": [self.service.pk],
            },
        )

        employee_user = get_user_model().objects.get(username="new-employee")
        employee_profile = StaffProfile.objects.get(user=employee_user)
        self.assertRedirects(
            response,
            reverse("employee-edit", args=[employee_profile.pk]),
        )
        self.assertTrue(employee_user.is_staff)
        self.assertFalse(employee_user.is_superuser)
        self.assertQuerySetEqual(
            employee_profile.services.all(),
            [self.service],
            transform=lambda item: item,
        )

    def test_owner_can_add_non_overlapping_weekly_hours(self):
        self.employee.working_hours.all().delete()
        response = self.client.post(
            reverse("working-hours"),
            {
                "employee": self.employee.pk,
                "weekday": "0",
                "starts_at": "09:00",
                "ends_at": "17:00",
            },
        )

        self.assertRedirects(
            response,
            f"{reverse('working-hours')}?employee={self.employee.pk}",
        )
        self.assertEqual(self.employee.working_hours.count(), 1)

        overlapping_response = self.client.post(
            reverse("working-hours"),
            {
                "employee": self.employee.pk,
                "weekday": "0",
                "starts_at": "10:00",
                "ends_at": "12:00",
            },
        )

        self.assertEqual(overlapping_response.status_code, 200)
        self.assertContains(overlapping_response, "overlap another shift")
        self.assertEqual(self.employee.working_hours.count(), 1)

    def test_online_booking_creates_customer_and_keeps_booking_history(self):
        self.client.logout()
        response = self.client.post(
            reverse("online-booking"),
            {
                "name": "Wanjiku M.",
                "phone": "(0722) 123-456",
                "email": "wanjiku@example.com",
                "service": self.service.pk,
                "appointment_date": timezone.localtime(
                    future_booking_datetime()
                ).strftime("%Y-%m-%dT%H:%M"),
                "location": "salon",
                "home_address": "",
                "notes": "First visit",
            },
        )

        self.assertRedirects(response, reverse("online-booking"))
        self.assertEqual(customer.objects.count(), 2)
        new_customer = customer.objects.get(phone_normalized="0722123456")
        appointment = Appointment.objects.get(customer=new_customer)
        self.assertEqual(appointment.status, "pending")
        self.assertEqual(appointment.notes, "First visit")

        follow_up = self.client.post(
            reverse("online-booking"),
            {
                "name": "Wanjiku M.",
                "phone": "0722 123 456",
                "email": "wanjiku@example.com",
                "service": self.service.pk,
                "appointment_date": timezone.localtime(
                    future_booking_datetime(days=2)
                ).strftime("%Y-%m-%dT%H:%M"),
                "location": "salon",
                "home_address": "",
                "notes": "",
            },
        )

        self.assertRedirects(follow_up, reverse("online-booking"))
        self.assertEqual(customer.objects.count(), 2)
        self.assertEqual(Appointment.objects.filter(customer=new_customer).count(), 2)

    def test_customer_registration_creates_account_and_logs_customer_in(self):
        self.client.logout()
        response = self.client.post(
            reverse("customer-register"),
            {
                "name": "Wanjiku M.",
                "phone": "(0722) 123-456",
                "email": "WANJIKU@example.com",
                "password1": "A-different-long-pass-928!",
                "password2": "A-different-long-pass-928!",
            },
        )

        self.assertRedirects(response, reverse("customer-dashboard"))
        profile = customer.objects.get(phone_normalized="0722123456")
        self.assertIsNotNone(profile.account)
        self.assertEqual(profile.account.email, "wanjiku@example.com")
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_staff_can_sign_in_with_superuser_username(self):
        self.client.logout()

        response = self.client.post(
            reverse("login"),
            {"username": "staff", "password": "test-password"},
        )

        self.assertRedirects(response, reverse("home"))
        self.assertEqual(
            int(self.client.session["_auth_user_id"]),
            self.staff.pk,
        )

    def test_user_can_sign_in_with_email_when_email_is_not_username(self):
        User = get_user_model()
        account = User.objects.create_superuser(
            username="studio-owner",
            email="owner@example.com",
            password="test-password",
        )
        self.client.logout()

        response = self.client.post(
            reverse("login"),
            {"username": "OWNER@example.com", "password": "test-password"},
        )

        self.assertRedirects(response, reverse("home"))
        self.assertEqual(
            int(self.client.session["_auth_user_id"]),
            account.pk,
        )

    def test_customer_can_update_profile_and_email_login(self):
        account = get_user_model().objects.create_user(
            username="amina@example.com",
            email="amina@example.com",
            password="A-different-long-pass-928!",
        )
        self.customer.account = account
        self.customer.save()
        self.client.force_login(account)

        response = self.client.post(
            reverse("customer-profile"),
            {
                "name": "Amina W.",
                "phone": "(0712) 111-222",
                "email": "amina.new@example.com",
            },
        )

        self.assertRedirects(response, reverse("customer-dashboard"))
        self.customer.refresh_from_db()
        account.refresh_from_db()
        self.assertEqual(self.customer.name, "Amina W.")
        self.assertEqual(self.customer.phone_normalized, "0712111222")
        self.assertEqual(account.username, "amina.new@example.com")
        self.assertEqual(account.email, "amina.new@example.com")

    def test_public_service_menu_registration_and_login_pages_render(self):
        self.client.logout()

        for route in ("service-catalog", "customer-register", "login"):
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 200)

    def test_booking_page_uses_shared_sidebar_and_preselects_chosen_service(self):
        self.client.logout()

        response = self.client.get(
            reverse("online-booking"),
            {"service": self.service.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Our services")
        self.assertContains(response, "Book appointment")
        self.assertContains(
            response,
            f'<option value="{self.service.pk}" selected>',
            html=False,
        )
        self.assertContains(response, 'name="location"')
        self.assertNotContains(response, 'type="radio"')
        self.assertContains(response, "tap <strong>Share</strong>")

    def test_booking_requires_address_for_home_service_and_saves_location(self):
        self.client.logout()
        data = {
            "name": "Wanjiku M.",
            "phone": "0722123456",
            "email": "wanjiku@example.com",
            "service": self.service.pk,
            "appointment_date": timezone.localtime(
                future_booking_datetime()
            ).strftime("%Y-%m-%dT%H:%M"),
            "location": "home",
            "home_address": "",
            "maps_url": "",
            "notes": "",
        }

        invalid_response = self.client.post(reverse("online-booking"), data)
        self.assertEqual(invalid_response.status_code, 200)
        self.assertEqual(Appointment.objects.count(), 0)
        self.assertContains(
            invalid_response,
            "Enter a home address or add a Google Maps link.",
        )

        data["home_address"] = "12 Garden Road, Kilimani"
        valid_response = self.client.post(reverse("online-booking"), data)

        self.assertRedirects(valid_response, reverse("online-booking"))
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.location, "home")
        self.assertEqual(appointment.home_address, "12 Garden Road, Kilimani")
        self.assertEqual(appointment.maps_url, "")

    def test_home_booking_accepts_valid_google_maps_link_and_rejects_other_hosts(self):
        self.client.logout()
        data = {
            "name": "Wanjiku M.",
            "phone": "0722123456",
            "email": "",
            "service": self.service.pk,
            "appointment_date": timezone.localtime(
                future_booking_datetime()
            ).strftime("%Y-%m-%dT%H:%M"),
            "location": "home",
            "home_address": "",
            "maps_url": "https://maps.app.goo.gl/example",
            "notes": "",
        }

        valid_response = self.client.post(reverse("online-booking"), data)

        self.assertRedirects(valid_response, reverse("online-booking"))
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.maps_url, "https://maps.app.goo.gl/example")
        self.client.force_login(self.staff)
        staff_response = self.client.get(reverse("appointments"))
        self.assertContains(staff_response, "Open map")
        self.assertContains(
            staff_response,
            'href="https://maps.app.goo.gl/example"',
        )

        self.client.logout()
        data["phone"] = "0700123456"
        data["maps_url"] = "https://example.com/my-location"
        invalid_response = self.client.post(reverse("online-booking"), data)

        self.assertEqual(invalid_response.status_code, 200)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertContains(invalid_response, "secure Google Maps share link")

    def test_account_booking_is_attached_to_logged_in_customer(self):
        account = get_user_model().objects.create_user(
            username="amina@example.com",
            email="amina@example.com",
            password="A-different-long-pass-928!",
        )
        self.customer.account = account
        self.customer.save()
        self.client.force_login(account)

        response = self.client.post(
            reverse("online-booking"),
            {
                "service": self.service.pk,
                "appointment_date": timezone.localtime(
                    future_booking_datetime()
                ).strftime("%Y-%m-%dT%H:%M"),
                "location": "salon",
                "home_address": "",
                "notes": "Account booking",
            },
        )

        self.assertRedirects(response, reverse("customer-dashboard"))
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(Appointment.objects.get().customer_id, self.customer.pk)

    def test_customer_dashboard_only_shows_own_history(self):
        account = get_user_model().objects.create_user(
            username="amina@example.com",
            email="amina@example.com",
            password="A-different-long-pass-928!",
        )
        self.customer.account = account
        self.customer.save()
        past_appointment = Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            appointment_date=timezone.now() - timedelta(days=1),
            status="completed",
        )
        other_customer = customer.objects.create(
            name="Other customer",
            phone="0799999999",
        )
        Appointment.objects.create(
            customer=other_customer,
            service=self.service,
            appointment_date=timezone.now() + timedelta(days=2),
        )
        self.client.force_login(account)

        response = self.client.get(reverse("customer-dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["completed_visits"], 1)
        self.assertContains(response, "Manicure")
        self.assertNotContains(response, "Other customer")
        self.assertEqual(len(response.context["appointment_history"]), 1)

    def test_customer_can_request_cancellation_for_only_their_own_future_booking(self):
        account = get_user_model().objects.create_user(
            username="amina@example.com",
            email="amina@example.com",
            password="A-different-long-pass-928!",
        )
        self.customer.account = account
        self.customer.save()
        own_appointment = Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            appointment_date=timezone.now() + timedelta(days=1),
            status="confirmed",
        )
        other_customer = customer.objects.create(name="Other", phone="0799999999")
        other_appointment = Appointment.objects.create(
            customer=other_customer,
            service=self.service,
            appointment_date=timezone.now() + timedelta(days=1),
        )
        self.client.force_login(account)

        own_response = self.client.post(
            reverse("appointment-cancel-request", args=[own_appointment.pk])
        )
        other_response = self.client.post(
            reverse("appointment-cancel-request", args=[other_appointment.pk])
        )

        self.assertRedirects(own_response, reverse("customer-dashboard"))
        self.assertRedirects(other_response, reverse("customer-dashboard"))
        own_appointment.refresh_from_db()
        other_appointment.refresh_from_db()
        self.assertTrue(own_appointment.cancellation_requested)
        self.assertFalse(other_appointment.cancellation_requested)

    def test_staff_can_confirm_booking_and_customer_cannot_access_staff_pages(self):
        appointment = Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            assigned_employee=self.employee,
            appointment_date=timezone.now() + timedelta(days=1),
        )
        response = self.client.post(
            reverse("appointment-action", args=[appointment.pk]),
            {"action": "confirm"},
        )
        self.assertRedirects(response, reverse("appointments"))
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, "confirmed")

        customer_account = get_user_model().objects.create_user(
            username="client@example.com",
            email="client@example.com",
            password="A-different-long-pass-928!",
        )
        self.client.force_login(customer_account)
        self.assertEqual(self.client.get(reverse("home")).status_code, 302)
        self.assertEqual(self.client.get(reverse("appointments")).status_code, 403)
        forbidden_action = self.client.post(
            reverse("appointment-action", args=[appointment.pk]),
            {"action": "cancel"},
        )
        self.assertEqual(forbidden_action.status_code, 302)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, "confirmed")

    def test_online_booking_matches_existing_customer_by_normalized_phone(self):
        self.client.logout()
        response = self.client.post(
            reverse("online-booking"),
            {
                "name": "Amina K.",
                "phone": "(0712) 345-678",
                "email": "",
                "service": self.service.pk,
                "appointment_date": timezone.localtime(
                    future_booking_datetime()
                ).strftime("%Y-%m-%dT%H:%M"),
                "location": "salon",
                "home_address": "",
                "notes": "",
            },
        )

        self.assertRedirects(response, reverse("online-booking"))
        self.assertEqual(customer.objects.count(), 1)
        self.assertEqual(
            Appointment.objects.get().customer_id,
            self.customer.pk,
        )

    def test_online_booking_rejects_past_appointments_and_unavailable_services(self):
        self.client.logout()
        self.service.is_available = False
        self.service.save()
        response = self.client.post(
            reverse("online-booking"),
            {
                "name": "Grace N.",
                "phone": "0700000000",
                "email": "",
                "service": self.service.pk,
                "appointment_date": timezone.localtime(
                    timezone.now() - timedelta(days=1)
                ).strftime("%Y-%m-%dT%H:%M"),
                "location": "salon",
                "home_address": "",
                "notes": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(customer.objects.count(), 1)
        self.assertEqual(Appointment.objects.count(), 0)
        self.assertContains(response, "future")

    def test_guest_can_book_but_staff_pages_require_login(self):
        self.client.logout()

        self.assertEqual(self.client.get(reverse("online-booking")).status_code, 200)
        response = self.client.get(reverse("customers"))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("/login/"))

    def test_customer_and_service_with_appointments_cannot_be_deleted(self):
        appointment = Appointment.objects.create(
            customer=self.customer,
            service=self.service,
            appointment_date=timezone.now() + timedelta(days=1),
        )

        customer_response = self.client.post(
            reverse("customer-delete", args=[self.customer.pk])
        )
        service_response = self.client.post(
            reverse("service-delete", args=[self.service.pk])
        )

        self.assertRedirects(customer_response, reverse("customers"))
        self.assertRedirects(service_response, reverse("services"))
        self.assertTrue(customer.objects.filter(pk=self.customer.pk).exists())
        self.assertTrue(service.objects.filter(pk=self.service.pk).exists())
        self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
