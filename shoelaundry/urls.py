from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.http import Http404
from django.shortcuts import redirect
from app.models import CollectionPoint_db

from app import views
from collectionpoint import views as cp_scan_views


# ── QR redirect handler ───────────────────────────────────────────────────────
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

    # ── CP QR scan flow (PUBLIC — no login required) ──────────────────────────
    path('cp-scan/<str:cp_code>/',
         cp_scan_views.cp_qr_landing,        name='cp_qr_landing'),
    path('cp-scan/<str:cp_code>/lookup/',
         cp_scan_views.cp_qr_tag_lookup,     name='cp_qr_tag_lookup'),
    path('cp-scan/<str:cp_code>/order/new/',
         cp_scan_views.cp_qr_new_order,      name='cp_qr_new_order'),
    path('cp-scan/<str:cp_code>/order/<int:pk>/edit/',
         cp_scan_views.cp_qr_edit_order,     name='cp_qr_edit_order'),
    path('cp-scan/<str:cp_code>/order/<int:pk>/success/',
         cp_scan_views.cp_qr_success,        name='cp_qr_success'),

    # ── Razorpay order creation (AJAX, called from CP scan pages) ─────────────
    # NOTE: csrf_exempt is applied inside the view itself via @csrf_exempt
    path('cp-scan/payment/create/',
         cp_scan_views.cp_scan_payment_create, name='cp_scan_payment_create'),
    # ─────────────────────────────────────────────────────────────────────────
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL,  document_root=settings.MEDIA_ROOT)