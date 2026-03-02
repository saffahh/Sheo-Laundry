from django.shortcuts import render
from django.shortcuts import render,redirect
from django.contrib.auth import authenticate,login
from django.contrib.auth.models import User
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth import logout


def index(request):
    return render(request, 'index.html')
    

# def admin_login(request):
#     if request.method == 'POST':
#         u = request.POST.get('username')
#         p = request.POST.get('password')
#         user = authenticate(request, username=u, password=p)
        
#         if user is not None:
#             login(request, user)
#             return redirect('admin_home')  # Redirect to your home page
#         else:
#             messages.error(request, "Invalid username or password.")
            
#     return render(request, 'admin/admin_login.html') 

# def admin_logout(request):
#     del request.session['Adm_id']
#     return redirect('/')




def admin_login(request):
    saved_message = None

    if request.method == 'POST':
        u = request.POST.get('username', '').strip()
        p = request.POST.get('password', '').strip()

        user = authenticate(request, username=u, password=p)

        if user is not None and user.is_superuser:
            login(request, user)
            return redirect('admin_home')
        else:
            saved_message = True

    return render(request, 'admin/admin_login.html', {'saved_message': saved_message})



def admin_logout(request):
    logout(request)
    return redirect('admin_login')

from django.shortcuts import redirect
from django.http import Http404

from app.models import CollectionPoint_db, Scanner_db


def qr_redirect(request):
    barcode = request.GET.get('barcode', '').strip()

    if not barcode:
        raise Http404("No barcode provided.")

    # ── Collection Point QR ───────────────────────────────────────────────
    # CP QR codes encode their collection_point_code (e.g. CP001, CP003)
    cp = CollectionPoint_db.objects.filter(
        collection_point_code=barcode, is_active=True
    ).first()

    if cp:
        # Redirect to the scan-landing page for this collection point
        return redirect('cp_scan_landing', cp_code=cp.collection_point_code)

    # ── Scanner / Item-Tag QR ─────────────────────────────────────────────
    # Tag QR codes encode the scanner_label (e.g. TAG-001)
    scanner = (
        Scanner_db.objects.filter(scanner_label=barcode).first()
        or Scanner_db.objects.filter(scanner_code=barcode).first()
    )

    if scanner:
        # A tag QR scanned directly (outside CP flow) — nothing to do yet.
        # You can extend this branch later (e.g. show order status page).
        raise Http404(f"Tag '{barcode}' found but no direct URL handler defined. "
                      f"Scan the collection-point QR first.")

    # ── Unknown barcode ───────────────────────────────────────────────────
    raise Http404(f"No collection point or scanner found for barcode '{barcode}'.")




 

# Create your views here.
