from django.urls import path
from . import views

urlpatterns = [
    path('rates/', views.get_all_rates, name='get-all-rates'),
    path('rates/history/', views.get_rate_history, name='rate-history'),
    path('rates/fluctuation/', views.get_rate_fluctuation, name='rate-fluctuation'),
    path('rates/<str:currency>/', views.get_single_rate, name='get-single-rate'),
    path('convert/', views.convert_currency, name='convert-currency'),
    path('convert/batch/', views.convert_batch, name='convert-batch'),
    path('health/', views.health_check, name='health-check'),
    path('internal/capture-snapshot/', views.capture_snapshot_cron, name='capture-snapshot-cron'),
    path('internal/capture-health/', views.capture_health_cron, name='capture-health-cron'),
]
