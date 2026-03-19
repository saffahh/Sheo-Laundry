from django.urls import path
from . import views
import zipfile, io
from django.http import HttpResponse

urlpatterns = [
    path('home', views.home, name='admin_home'),  

    path('managers/',views.managers_list,   name='managers_list'),
    path('managers/add/',views.add_manager,     name='add_manager'),
    path('managers/update/<int:manager_id>/', views.update_manager, name='update_manager'),
    path('managers/delete/<int:manager_id>/', views.delete_manager, name='delete_manager'),

    path('service-centres/',                          views.service_centres_list,    name='service_centres_list'),
    path('service-centres/add/',                      views.add_service_centre,      name='add_service_centre'),
    path('service-centres/update/<int:centre_id>/',   views.update_service_centre,   name='update_service_centre'),
    path('service-centres/delete/<int:centre_id>/',   views.delete_service_centre,   name='delete_service_centre'),

    path('categories/',                         views.categories_list,   name='categories_list'),
    path('categories/add/',                     views.add_category,      name='add_category'),
    path('categories/update/<int:category_id>/', views.update_category,  name='update_category'),
    path('categories/delete/<int:category_id>/', views.delete_category,  name='delete_category'),

    path('services/',                          views.services_list,   name='services_list'),
    path('services/add/',                      views.add_service,     name='add_service'),
    path('services/update/<int:service_id>/',  views.update_service,  name='update_service'),
    path('services/delete/<int:service_id>/',  views.delete_service,  name='delete_service'),
    path('service-centres/<int:centre_id>/', views.admin_view_service_centre, name='admin_view_service_centre'),
    path('services/<int:service_id>/',   views.view_service,    name='view_service'),
   

    path('stores/', views.stores_list, name='stores_list'),
    path('stores/add/', views.add_store, name='add_store'),
    path('stores/update/<int:store_id>/', views.update_store, name='update_store'),
    path('stores/delete/<int:store_id>/', views.delete_store, name='delete_store'),

    path('stores/', views.stores_list, name='stores_list'),
    path('stores/add/', views.add_store, name='add_store'),
    path('stores/update/<int:store_id>/', views.update_store, name='update_store'),
    path('stores/delete/<int:store_id>/', views.delete_store, name='delete_store'),
    path('stores/<int:store_id>/', views.admin_store_detail, name='admin_store_detail'),

    path('collection-points/',               views.collection_points_list,    name='collection_points_list'),
    path('collection-points/add/',           views.add_collection_point,      name='add_collection_point'),
    path('collection-points/update/<int:cp_id>/', views.update_collection_point, name='update_collection_point'),
    path('collection-points/delete/<int:cp_id>/', views.delete_collection_point, name='delete_collection_point'),
    path('collection-points/<int:cp_id>/', views.admin_cp_detail, name='admin_cp_detail'),

    # Scanners
    path('scanners/',                             views.scanners_list,           name='scanners_list'),
    path('scanners/bulk-create/',                 views.bulk_create_scanners,    name='bulk_create_scanners'),
    path('scanners/download-zip/',                views.download_scanner_qr_zip, name='download_scanner_qr_zip'),
    path('scanners/delete/<int:scanner_id>/',     views.delete_scanner,          name='delete_scanner'),
    path('scanners/reset/<int:scanner_id>/',      views.reset_scanner,           name='reset_scanner'),

    path('orders/', views.admin_all_orders, name='admin_all_orders'),
    path('orders/stores/', views.admin_store_orders, name='admin_store_orders'),
    path('orders/<int:pk>/', views.admin_order_detail, name='admin_order_detail'),
    path('cp-orders/', views.admin_cp_orders, name='admin_cp_orders'),

    path('customers/', views.admin_customers, name='admin_customers'),
    path('customers/<int:customer_id>/', views.admin_customer_detail, name='admin_customer_detail'),

    path('invoices/', views.admin_invoices, name='admin_invoices'),

    path('settings/',         views.admin_settings, name='admin_settings'),
    
    path('update-password/', views.update_password, name='update_password'),
    path('orders/<int:pk>/refund/',        views.process_refund,            name='process_refund'),
    path('orders/<int:pk>/update-status/', views.admin_update_order_status, name='admin_update_order_status'),
    path('reports/sales/', views.admin_sales_report, name='admin_sales_report'),
    path('reports/best-service/', views.admin_best_service_report, name='admin_best_service_report'),
    path('reports/invoices/', views.admin_invoice_report, name='admin_invoice_report'),
    path('reports/customers/', views.admin_customer_report, name='admin_customer_report'),
    path('reports/customer-dues/', views.admin_customer_due_report, name='admin_customer_due_report'),
    path('reports/income/', views.admin_income_report, name='admin_income_report'),
    path('reports/annual/', views.admin_annual_report, name='admin_annual_report'),

    path('reviews/',                        views.customer_review,      name='customer_review'),
    path('reviews/detail/',                 views.customer_review_view, name='customer_review_view'),
    path('reviews/<int:review_id>/approve/', views.approve_review,       name='approve_review'),
    path('reviews/<int:review_id>/reject/',  views.reject_review,        name='reject_review'),
    path('reviews/<int:review_id>/delete/',  views.delete_review,        name='delete_review'),

    path('support/',              views.admin_support_messages, name='admin_support_messages'),
    path('support/update-status/', views.support_update_status,  name='support_update_status'),
    path('support/delete/',        views.support_delete_message, name='support_delete_message'),

    
    path('enquiries/',            views.admin_enquiries,        name='admin_enquiries'),
    path('enquiries/update/',     views.enquiry_update_status,  name='enquiry_update_status'),
    path('enquiries/delete/',     views.enquiry_delete,         name='enquiry_delete'),
    path('notifications/poll/', views.admin_notifications_poll, name='admin_notifications_poll'),
    path('notifications/stream/', views.admin_notifications_stream, name='admin_notifications_stream'),
    path('search/', views.admin_search, name='admin_search'),

] 