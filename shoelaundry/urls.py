from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.http import Http404
from django.shortcuts import redirect
from app.models import *
from app import views
from collectionpoint import views as cp_scan_views



def qr_redirect(request):
    barcode = request.GET.get('barcode', '').strip()
    if not barcode:
        raise Http404("No barcode provided.")
    cp = CollectionPoint_db.objects.filter(
        collection_point_code=barcode, is_active=True
    ).first()
    if cp:
        return redirect('cp_qr_landing', cp_code=cp.collection_point_code)
    raise Http404(f"No handler for barcode '{barcode}'.")

urlpatterns = [
    path('admin/', admin.site.urls),
    path('web/', include('shoe_admin.urls')),
    path('web/', views.admin_login, name="admin_login"),
    path('logout/', views.admin_logout, name='admin_logout'),
    path('', views.index, name='index'),
    path('servicecentre/', include('servicecentre.urls')),
    path('store/', include('store.urls')),
    path('collection-point/', include('collectionpoint.urls')),
    path('qr', qr_redirect, name='qr_redirect'),


    path('cp-scan/payment/create/',
         cp_scan_views.cp_scan_payment_create, name='cp_scan_payment_create'),

    path('cp-scan/customer-lookup/',
         cp_scan_views.cp_customer_lookup,     name='cp_customer_lookup'),

    path('cp-scan/<str:cp_code>/',
         cp_scan_views.cp_qr_landing,          name='cp_qr_landing'),
    path('cp-scan/<str:cp_code>/lookup/',
         cp_scan_views.cp_qr_tag_lookup,       name='cp_qr_tag_lookup'),
    path('cp-scan/<str:cp_code>/order/new/',
         cp_scan_views.cp_qr_new_order,        name='cp_qr_new_order'),
    path('cp-scan/<str:cp_code>/order/<int:pk>/edit/',
         cp_scan_views.cp_qr_edit_order,       name='cp_qr_edit_order'),
    path('cp-scan/<str:cp_code>/order/<int:pk>/success/',
         cp_scan_views.cp_qr_success,          name='cp_qr_success'),

    path('',                      views.index,               name='index'),
    path('order/<str:order_id>/', views.order_detail,        name='order_detail'),

    # ── Payment (AJAX) ────────────────────────────────────────
    path('payment/verify/',       views.razorpay_verify,     name='razorpay_verify'),

    # ── Static pages ──────────────────────────────────────────
    path('about/',                views.about_us,             name='about_us'),
    path('contact/',              views.contact_us,           name='contact_us'),
    path('support/',              views.support,              name='support'),
    path('privacy-policy/',       views.privacy_policy,       name='privacy_policy'),
    path('terms/',                views.terms_and_conditions, name='terms_and_conditions'),
    path('shipping-policy/',      views.shipping_policy,      name='shipping_policy'),
    path('refund-policy/',        views.return_refund_policy, name='return_refund_policy'),
    path('order/review/submit/', views.submit_review, name='submit_review'),
]


if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL,  document_root=settings.MEDIA_ROOT)