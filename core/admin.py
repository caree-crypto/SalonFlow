from django.contrib import admin

from .models import customer, service, Appointment

# Register your models here.
admin.site.register(customer)
admin.site.register(service)
admin.site.register(Appointment)
