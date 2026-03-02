# ─────────────────────────────────────────────────────────────────────────────
# ADD THESE TO YOUR MAIN urls.py  (project-level)
# These are PUBLIC routes — no login required — reached via QR scan
# ─────────────────────────────────────────────────────────────────────────────

from django.urls import path
  # adjust import path to match your app name
from collectionpoint import views
  # adjust import path to match your app name
  # adjust import path to match your app name

urlpatterns = [



path('cp-scan/<str:cp_code>/',                        views.cp_qr_landing,    name='cp_qr_landing'),
path('cp-scan/<str:cp_code>/lookup/',                 views.cp_qr_tag_lookup, name='cp_qr_tag_lookup'),
path('cp-scan/<str:cp_code>/order/new/',              views.cp_qr_new_order,  name='cp_qr_new_order'),
path('cp-scan/<str:cp_code>/order/<int:pk>/edit/',    views.cp_qr_edit_order, name='cp_qr_edit_order'),
path('cp-scan/<str:cp_code>/order/<int:pk>/success/', views.cp_qr_success,    name='cp_qr_success'),
]


# Then in your main urlpatterns, include like:
# urlpatterns += urlpatterns_cp_scan