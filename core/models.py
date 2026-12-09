import re

from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError


class customer(models.Model):
    account = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="salon_customer",
    )
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=20)
    phone_normalized = models.CharField(max_length=20, blank=True, db_index=True)
    email = models.EmailField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        self.phone_normalized = re.sub(r"\D", "", self.phone)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class service(models.Model):
    DURATION_UNIT_CHOICES = [
        ("minutes", "Minutes"),
        ("hours", "Hours"),
    ]

    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    duration = models.PositiveIntegerField(default=3)
    duration_unit = models.CharField(
        max_length=7,
        choices=DURATION_UNIT_CHOICES,
        default="hours",
    )
    is_available = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    @property
    def formatted_duration(self):
        unit = {"minutes": "minute", "hours": "hour"}[self.duration_unit]
        if self.duration != 1:
            unit += "s"
        return f"{self.duration} {unit}"

    @property
    def duration_minutes(self):
        if self.duration_unit == "hours":
            return self.duration * 60
        return self.duration


class StaffProfile(models.Model):
    ROLE_CHOICES = [
        ("owner", "Owner"),
        ("employee", "Employee"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="staff_profile",
    )
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default="employee")
    services = models.ManyToManyField(
        service,
        blank=True,
        related_name="qualified_staff",
    )

    def __str__(self):
        return f"{self.user.get_username()} ({self.get_role_display()})"


class WorkingHour(models.Model):
    WEEKDAY_CHOICES = [
        (0, "Monday"),
        (1, "Tuesday"),
        (2, "Wednesday"),
        (3, "Thursday"),
        (4, "Friday"),
        (5, "Saturday"),
        (6, "Sunday"),
    ]

    employee = models.ForeignKey(
        StaffProfile,
        on_delete=models.CASCADE,
        related_name="working_hours",
    )
    weekday = models.PositiveSmallIntegerField(choices=WEEKDAY_CHOICES)
    starts_at = models.TimeField()
    ends_at = models.TimeField()

    class Meta:
        ordering = ["weekday", "starts_at"]

    def clean(self):
        super().clean()
        if self.starts_at and self.ends_at and self.starts_at >= self.ends_at:
            raise ValidationError({"ends_at": "End time must be after start time."})
        if self.employee_id and self.weekday is not None and self.starts_at and self.ends_at:
            overlapping_hours = WorkingHour.objects.filter(
                employee_id=self.employee_id,
                weekday=self.weekday,
                starts_at__lt=self.ends_at,
                ends_at__gt=self.starts_at,
            )
            if self.pk:
                overlapping_hours = overlapping_hours.exclude(pk=self.pk)
            if overlapping_hours.exists():
                raise ValidationError(
                    "These working hours overlap another shift for this day."
                )

    def __str__(self):
        return f"{self.employee} - {self.get_weekday_display()}"


class UnavailabilityRequest(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending owner approval"),
        ("approved", "Approved"),
        ("declined", "Declined"),
    ]

    employee = models.ForeignKey(
        StaffProfile,
        on_delete=models.CASCADE,
        related_name="unavailability_requests",
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    reason = models.CharField(max_length=255)
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default="pending",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["starts_at"]

    def clean(self):
        super().clean()
        if self.starts_at and self.ends_at and self.starts_at >= self.ends_at:
            raise ValidationError({"ends_at": "End must be after start."})

    def __str__(self):
        return f"{self.employee} unavailable from {self.starts_at}"


class Appointment(models.Model):
    LOCATION_CHOICES = [
        ("salon", "At the salon"),
        ("home", "At my home"),
    ]
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed"),
        ("completed", "Completed"),
        ("cancelled", "Cancelled"),
    ]

    customer = models.ForeignKey(
        customer, on_delete=models.PROTECT, related_name="appointments"
    )
    service = models.ForeignKey(
        service, on_delete=models.PROTECT, related_name="appointments"
    )
    assigned_employee = models.ForeignKey(
        StaffProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="appointments",
    )
    appointment_date = models.DateTimeField()
    location = models.CharField(
        max_length=10,
        choices=LOCATION_CHOICES,
        default="salon",
    )
    home_address = models.CharField(max_length=255, blank=True)
    maps_url = models.URLField(max_length=500, blank=True)
    cancellation_requested = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.customer.name} - {self.service.name}"
