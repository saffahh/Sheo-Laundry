from django.urls import path
from . import views

urlpatterns = [
    path('', views.store_login, name='store_login'),
    path('logout/', views.store_logout, name='store_logout'),
    path('home/', views.store_home, name='store_home'),
    path('order-form/', views.store_order_form, name='store_order_form'),

     # ── Sales ──
    path('orders/all/',    views.all_orders,          name='all_orders'),
    path('orders/',        views.store_orderss,       name='store_orders'),

    # ── Order Detail ──
    path('orders/<str:order_id>/', views.store_order_detail, name='store_order_detail'),
    path('orders/<str:order_id>/update-status/', views.store_update_order_status, name='store_update_order_status'),
    path('customer-lookup/', views.customer_lookup, name='customer_lookup'),
    path('store/orders/<str:order_id>/edit/', views.store_edit_order, name='store_edit_order'),

     # ── Customers ──
    path('customers/',                  views.store_customers,        name='store_customers'),
    path('customers/<int:customer_id>/', views.store_customer_detail, name='store_customer_detail'),

    path('reports/orders/', views.store_order_report, name='store_order_report'),
    path('store/reports/customers/',           views.store_customer_report, name='store_customer_report'),



   
]