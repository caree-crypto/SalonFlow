from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.SalonLoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(next_page="login"), name="logout"),
    path("register/", views.customer_registration, name="customer-register"),
    path("book/", views.online_booking, name="online-booking"),
    path("book/slots/", views.booking_slots, name="booking-slots"),
    path("my-account/", views.customer_dashboard, name="customer-dashboard"),
    path(
        "my-account/profile/",
        views.customer_profile,
        name="customer-profile",
    ),
    path(
        "my-account/appointments/<int:pk>/cancel/",
        views.request_cancellation,
        name="appointment-cancel-request",
    ),
    path("service-menu/", views.service_catalog, name="service-catalog"),
    path("calendar/", views.weekly_calendar, name="weekly-calendar"),
    path("availability/", views.working_hours, name="working-hours"),
    path(
        "availability/<int:pk>/delete/",
        views.delete_working_hour,
        name="working-hour-delete",
    ),
    path("unavailability/", views.unavailability, name="unavailability"),
    path(
        "unavailability/<int:pk>/review/",
        views.review_unavailability,
        name="unavailability-review",
    ),
    path("employees/", views.employee_list, name="employees"),
    path("employees/add/", views.employee_add, name="employee-add"),
    path(
        "employees/<int:pk>/edit/",
        views.employee_edit,
        name="employee-edit",
    ),
    path(
        "appointments/<int:pk>/action/",
        views.update_appointment_action,
        name="appointment-action",
    ),
    path("appointments/", views.AppointmentListView.as_view(), name="appointments"),
    path(
        "appointments/add/",
        views.AppointmentCreateView.as_view(),
        name="appointment-add",
    ),
    path(
        "appointments/<int:pk>/edit/",
        views.AppointmentUpdateView.as_view(),
        name="appointment-edit",
    ),
    path(
        "appointments/<int:pk>/delete/",
        views.AppointmentDeleteView.as_view(),
        name="appointment-delete",
    ),
    path("customers/", views.CustomerListView.as_view(), name="customers"),
    path("customers/add/", views.CustomerCreateView.as_view(), name="customer-add"),
    path(
        "customers/<int:pk>/edit/",
        views.CustomerUpdateView.as_view(),
        name="customer-edit",
    ),
    path(
        "customers/<int:pk>/delete/",
        views.CustomerDeleteView.as_view(),
        name="customer-delete",
    ),
    path("services/", views.ServiceListView.as_view(), name="services"),
    path("services/add/", views.ServiceCreateView.as_view(), name="service-add"),
    path(
        "services/<int:pk>/edit/",
        views.ServiceUpdateView.as_view(),
        name="service-edit",
    ),
    path(
        "services/<int:pk>/delete/",
        views.ServiceDeleteView.as_view(),
        name="service-delete",
    ),
]
