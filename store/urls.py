from django.urls import path
from . import views

urlpatterns = [
    path('', views.store_login, name='store_login'),
    path('logout/', views.store_logout, name='store_logout'),
    path('home/', views.store_home, name='store_home'),
    path('order/new/', views.store_order_form, name='store_order_new'), 
    path('order-form/', views.store_order_form, name='store_order_form'),
    path('store/analytics/', views.store_analytics, name='store_analytics'),

     # ── Sales ──
    path('orders/all/',    views.all_orders,          name='all_orders'),
    path('orders/',        views.store_orderss,       name='store_orders'),
    path('cp-orders/', views.store_cp_orders, name='store_cp_orders'),

    # ── Order Detail ──
    path('orders/<str:order_id>/', views.store_order_detail, name='store_order_detail'),
    path('orders/<str:order_id>/update-status/', views.store_update_order_status, name='store_update_order_status'),
    path('customer-lookup/', views.customer_lookup, name='customer_lookup'),
    path('orders/<str:order_id>/edit/', views.store_edit_order, name='store_edit_order'),
    path('scan/',          views.store_scan,        name='store_scan'),
    path('scan/lookup/',   views.store_scan_lookup,  name='store_scan_lookup'),

     # ── Customers ──
    path('customers/',                  views.store_customers,        name='store_customers'),
    path('customers/<int:customer_id>/', views.store_customer_detail, name='store_customer_detail'),

    path('reports/orders/', views.store_order_report, name='store_order_report'),
    path('reports/customers/', views.store_customer_report, name='store_customer_report'),

    path('payment/create-order/', views.create_razorpay_order,  name='create_razorpay_order'),
    path('payment/verify/',       views.verify_razorpay_payment, name='verify_razorpay_payment'),
    path('payment/cash/',         views.record_cash_payment,     name='record_cash_payment'),

    path('profile/', views.store_profile, name='store_profile'),
    path('orders/<str:order_id>/reset-scanner/', views.reset_scanner, name='reset_scanner'),

    # Add to your urls.py
    path('store/reviews/',          views.store_reviews,       name='store_reviews'),
    path('store/reviews/<int:review_id>/', views.store_review_detail, name='store_review_detail'),
    path('store/reports/services/', views.store_service_report, name='store_service_report'),



   
]