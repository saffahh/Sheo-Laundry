from django.urls import path
from . import views

urlpatterns = [
    # Auth
    path('',        views.sc_login,   name='sc_login'),
    path('logout/', views.sc_logout,  name='sc_logout'),

    # Management
    path('home/',              views.sc_home,             name='sc_home'),
    path('analytics/',         views.sc_analytics,        name='sc_analytics'),
    path('stores/',            views.sc_stores,           name='sc_stores'),
    path('stores/<int:store_id>/', views.sc_store_detail, name='sc_store_detail'),
    path('collection-points/', views.sc_collection_points, name='sc_collection_points'),
    path('collection-points/<int:cp_id>/', views.sc_cp_detail, name='sc_cp_detail'),
    path('scan/',        views.sc_scan,        name='sc_scan'),
    path('scan/lookup/', views.sc_scan_lookup, name='sc_scan_lookup'),
    # Sales
    path('orders/',            views.sc_all_orders,       name='sc_all_orders'),
    path('orders/<int:pk>/', views.sc_order_detail, name='sc_order_detail'),
    path('orders/store/',      views.sc_store_orders,     name='sc_store_orders'),
    path('orders/cp/',         views.sc_cp_orders,        name='sc_cp_orders'),
    path('customers/',         views.sc_customers,        name='sc_customers'),
    path('customers/<int:customer_id>/', views.sc_customer_detail, name='sc_customer_detail'),
    path('reviews/',           views.sc_reviews,          name='sc_reviews'),

    # Reports
    path('reports/orders/',    views.sc_order_report,     name='sc_order_report'),
    path('reports/customers/', views.sc_customer_report,  name='sc_customer_report'),
    path('reports/products/',  views.sc_product_report,   name='sc_product_report'),
     path('sc/reports/services/', views.sc_service_report, name='sc_service_report'),

    # Settings
    path('profile/',           views.sc_profile,          name='sc_profile'),

    # Add to your urls.py
    path('sc/reviews/',                      views.sc_reviews,       name='sc_reviews'),
    path('sc/reviews/<int:review_id>/',      views.sc_review_detail, name='sc_review_detail'),
]