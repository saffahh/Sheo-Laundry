from django.urls import path
from . import views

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
    path('services/view/<int:service_id>/', views.view_service, name='view_service'),


] 