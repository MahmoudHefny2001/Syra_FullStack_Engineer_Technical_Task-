from desk import views
from django.urls import path

urlpatterns = [
    path("api/health/", views.health),
    path("api/session/", views.session),
    path("api/orders/", views.orders),
    path("api/orders/<str:number>/", views.order_detail),
    path("api/refunds/", views.refunds),
    path("api/refunds/<uuid:refund_id>/", views.refund_detail),
    path("api/refunds/<uuid:refund_id>/review/", views.review),
    path("api/refunds/<uuid:refund_id>/approve/", views.approve),
    path("api/refunds/<uuid:refund_id>/reject/", views.reject),
]
