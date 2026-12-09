import re
from urllib.parse import urlsplit

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import (
    Appointment,
    StaffProfile,
    UnavailabilityRequest,
    WorkingHour,
    customer,
    service,
)
from .scheduling import available_employee_slots, employee_is_available


def validate_google_maps_link(value):
    if not value:
        return value

    parsed_url = urlsplit(value)
    hostname = (parsed_url.hostname or "").lower()
    is_google_maps_host = (
        hostname in {
            "maps.app.goo.gl",
            "goo.gl",
            "maps.google.com",
        }
        or (
            (
                hostname == "google.com"
                or hostname.endswith(".google.com")
            )
            and parsed_url.path.startswith("/maps")
        )
    )
    if parsed_url.scheme != "https" or not is_google_maps_host:
        raise ValidationError(
            "Enter a secure Google Maps share link, such as a maps.app.goo.gl link."
        )
    return value


class SalonAuthenticationForm(AuthenticationForm):
    def clean(self):
        username = self.cleaned_data.get("username")
        if username:
            user_model = get_user_model()
            manager = user_model._default_manager
            username_field = user_model.USERNAME_FIELD
            has_username = manager.filter(
                **{username_field: username}
            ).exists()
            if not has_username:
                email_field = user_model.get_email_field_name()
                matching_usernames = list(
                    manager.filter(**{f"{email_field}__iexact": username})
                    .values_list(username_field, flat=True)[:2]
                )
                if len(matching_usernames) == 1:
                    self.cleaned_data["username"] = matching_usernames[0]
        return super().clean()


class CustomerForm(forms.ModelForm):
    class Meta:
        model = customer
        fields = ["name", "phone", "email"]


class ServiceForm(forms.ModelForm):
    class Meta:
        model = service
        fields = [
            "name",
            "description",
            "price",
            "duration",
            "duration_unit",
            "is_available",
        ]
        labels = {"duration": "Duration"}


class EmployeeCreateForm(forms.Form):
    username = forms.CharField(max_length=150)
    email = forms.EmailField()
    password1 = forms.CharField(label="Temporary password", widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput)
    services = forms.ModelMultipleChoiceField(
        queryset=service.objects.filter(is_available=True).order_by("name"),
        widget=forms.CheckboxSelectMultiple,
        label="Services this employee can provide",
    )

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        User = get_user_model()
        if User._default_manager.filter(username__iexact=username).exists():
            raise ValidationError("That username is already in use.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        User = get_user_model()
        if User._default_manager.filter(email__iexact=email).exists():
            raise ValidationError("An account already uses this email.")
        return email

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "The passwords do not match.")
        if password1:
            validate_password(password1)
        return cleaned_data


class EmployeeServicesForm(forms.ModelForm):
    services = forms.ModelMultipleChoiceField(
        queryset=service.objects.filter(is_available=True).order_by("name"),
        widget=forms.CheckboxSelectMultiple,
        label="Services this employee can provide",
        required=False,
    )

    class Meta:
        model = StaffProfile
        fields = ["services"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["services"].queryset = service.objects.order_by("name")


class AppointmentForm(forms.ModelForm):
    assigned_employee = forms.ModelChoiceField(
        queryset=StaffProfile.objects.none(),
        required=False,
        label="Employee",
    )

    appointment_date = forms.DateTimeField(
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "step": 900},
            format="%Y-%m-%dT%H:%M",
        ),
    )

    class Meta:
        model = Appointment
        fields = [
            "customer",
            "service",
            "assigned_employee",
            "appointment_date",
            "location",
            "home_address",
            "maps_url",
            "status",
            "notes",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        available_services = service.objects.filter(is_available=True)
        if self.instance.pk:
            available_services |= service.objects.filter(pk=self.instance.service_id)
        self.fields["service"].queryset = available_services
        self.fields["assigned_employee"].queryset = (
            StaffProfile.objects.filter(
                role="employee",
                user__is_staff=True,
                user__is_active=True,
            )
            .select_related("user")
            .order_by("user__username")
        )

    def clean(self):
        cleaned_data = super().clean()
        appointment_date = cleaned_data.get("appointment_date")
        selected_service = cleaned_data.get("service")
        employee = cleaned_data.get("assigned_employee")
        if (
            appointment_date
            and selected_service
            and cleaned_data.get("status") in ["pending", "confirmed"]
        ):
            if employee is None:
                self.add_error(
                    "assigned_employee",
                    "Choose an employee for an active appointment.",
                )
            elif not employee_is_available(
                employee,
                selected_service,
                appointment_date,
                exclude_pk=self.instance.pk,
            ):
                self.add_error(
                    "appointment_date",
                    "This employee is not available for the full service time and 45-minute changeover.",
                )
        try:
            validate_google_maps_link(cleaned_data.get("maps_url"))
        except ValidationError as error:
            self.add_error("maps_url", error)
        if cleaned_data.get("location") == "home" and not cleaned_data.get(
            "home_address"
        ) and not cleaned_data.get("maps_url"):
            self.add_error(
                "home_address",
                "Enter a home address or add a Google Maps link.",
            )
        return cleaned_data


class WorkingHourForm(forms.ModelForm):
    class Meta:
        model = WorkingHour
        fields = ["weekday", "starts_at", "ends_at"]
        widgets = {
            "starts_at": forms.TimeInput(attrs={"type": "time"}),
            "ends_at": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, employee, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee
        self.instance.employee = employee


class UnavailabilityRequestForm(forms.ModelForm):
    class Meta:
        model = UnavailabilityRequest
        fields = ["starts_at", "ends_at", "reason"]
        widgets = {
            "starts_at": forms.DateTimeInput(
                attrs={"type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
            "ends_at": forms.DateTimeInput(
                attrs={"type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
        }

    def __init__(self, *args, employee, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee

    def clean(self):
        cleaned_data = super().clean()
        starts_at = cleaned_data.get("starts_at")
        ends_at = cleaned_data.get("ends_at")
        if ends_at and ends_at <= timezone.now():
            raise ValidationError("Unavailable time must end in the future.")
        if starts_at and ends_at and starts_at >= ends_at:
            self.add_error("ends_at", "End must be after start.")
        return cleaned_data


class OnlineBookingForm(forms.Form):
    name = forms.CharField(max_length=100, label="Your name")
    phone = forms.CharField(
        max_length=20,
        label="Phone number",
        help_text="Use the same number for future bookings so your visit history stays together.",
    )
    email = forms.EmailField(required=False)
    service = forms.ModelChoiceField(queryset=service.objects.none())
    appointment_date = forms.DateTimeField(
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "step": 900},
            format="%Y-%m-%dT%H:%M",
        ),
        label="Preferred date and time",
        help_text="Select a date above to see available times. Times are shown in the studio's Nairobi timezone; a 45-minute changeover is included.",
    )
    location = forms.ChoiceField(
        choices=Appointment.LOCATION_CHOICES,
        label="Where should we provide the service?",
    )
    home_address = forms.CharField(
        max_length=255,
        required=False,
        label="Home address",
        widget=forms.TextInput(
            attrs={"placeholder": "Street, building and area"}
        ),
    )
    maps_url = forms.URLField(
        required=False,
        max_length=500,
        label="Google Maps link",
        widget=forms.URLInput(
            attrs={"placeholder": "https://maps.app.goo.gl/..."}
        ),
        help_text="Optional if you entered an address. In Google Maps, tap Share and copy the link.",
    )
    notes = forms.CharField(required=False, widget=forms.Textarea)

    def __init__(self, *args, customer_profile=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.customer_profile = customer_profile
        if customer_profile is not None:
            for field_name in ("name", "phone", "email"):
                self.fields.pop(field_name)
        self.fields["service"].queryset = service.objects.filter(
            is_available=True
        ).order_by("name")

    def clean_phone(self):
        if self.customer_profile is not None:
            return self.customer_profile.phone_normalized
        phone = re.sub(r"\D", "", self.cleaned_data.get("phone", ""))
        if not 7 <= len(phone) <= 15:
            raise ValidationError("Enter a valid phone number.")
        return phone

    def clean_appointment_date(self):
        appointment_date = self.cleaned_data["appointment_date"]
        if appointment_date <= timezone.now():
            raise ValidationError("Choose a date and time in the future.")
        return appointment_date

    def clean(self):
        cleaned_data = super().clean()
        appointment_date = cleaned_data.get("appointment_date")
        selected_service = cleaned_data.get("service")
        if appointment_date and selected_service:
            available_slots = available_employee_slots(
                selected_service,
                timezone.localtime(appointment_date).date(),
            )
            assigned_employee = next(
                (
                    employee
                    for slot, employee in available_slots
                    if slot == appointment_date
                ),
                None,
            )
            if assigned_employee is None:
                self.add_error(
                    "appointment_date",
                    "No employee is available at that time. Choose one of the available time slots.",
                )
            else:
                cleaned_data["assigned_employee"] = assigned_employee
        try:
            validate_google_maps_link(cleaned_data.get("maps_url"))
        except ValidationError as error:
            self.add_error("maps_url", error)
        if cleaned_data.get("location") == "home" and not cleaned_data.get(
            "home_address"
        ) and not cleaned_data.get("maps_url"):
            self.add_error(
                "home_address",
                "Enter a home address or add a Google Maps link.",
            )
        return cleaned_data


class CustomerRegistrationForm(forms.Form):
    name = forms.CharField(max_length=100, label="Full name")
    phone = forms.CharField(max_length=20, label="Phone number")
    email = forms.EmailField(label="Email address")
    password1 = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput,
    )
    password2 = forms.CharField(
        label="Confirm password",
        strip=False,
        widget=forms.PasswordInput,
    )

    def clean_phone(self):
        phone = re.sub(r"\D", "", self.cleaned_data["phone"])
        if not 7 <= len(phone) <= 15:
            raise ValidationError("Enter a valid phone number.")
        return phone

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        User = get_user_model()
        if User.objects.filter(username__iexact=email).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "The passwords do not match.")
        if password1:
            validate_password(password1)
        return cleaned_data


class CustomerProfileForm(forms.ModelForm):
    email = forms.EmailField(label="Email address")

    class Meta:
        model = customer
        fields = ["name", "phone", "email"]

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account or self.instance.account

    def clean_phone(self):
        phone = re.sub(r"\D", "", self.cleaned_data["phone"])
        if not 7 <= len(phone) <= 15:
            raise ValidationError("Enter a valid phone number.")
        return phone

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        User = get_user_model()
        if User.objects.filter(username__iexact=email).exclude(
            pk=self.account.pk
        ).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    def save(self, commit=True):
        profile = super().save(commit=False)
        profile.phone = self.cleaned_data["phone"]
        if commit:
            profile.save()
            self.account.email = self.cleaned_data["email"]
            self.account.username = self.cleaned_data["email"]
            self.account.save(update_fields=["email", "username"])
        return profile
