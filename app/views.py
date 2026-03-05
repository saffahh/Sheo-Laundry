from django.shortcuts import render
from django.shortcuts import render,redirect
from django.contrib.auth import authenticate,login
from django.contrib.auth.models import User
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth import logout
from app.models import *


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
from django.shortcuts import render, redirect
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Sum
from decimal import Decimal
import json, hmac, hashlib

from app.models import (
    ServiceOrder_db,
    ServiceOrderItem_db,
    Customer_db,
    PaymentTransaction_db,
)

try:
    import razorpay
    from django.conf import settings
    RAZORPAY_AVAILABLE = True
except ImportError:
    RAZORPAY_AVAILABLE = False


# ── Helpers ───────────────────────────────────────────────────────────────────

def get_razorpay_client():
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def verify_razorpay_sig(rz_order_id, rz_payment_id, rz_signature):
    try:
        msg      = f'{rz_order_id}|{rz_payment_id}'.encode()
        expected = hmac.new(
            settings.RAZORPAY_KEY_SECRET.encode(), msg, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, rz_signature)
    except Exception:
        return False


ORDER_STEPS = ['Pending', 'Processing', 'Ready', 'Delivered']


def build_steps(order):
    status = order.order_status
    steps  = []
    if status == 'Cancelled':
        for label in ORDER_STEPS:
            steps.append({'label': label, 'state': 'cancelled'})
        return steps
    for label in ORDER_STEPS:
        idx        = ORDER_STEPS.index(label)
        status_idx = ORDER_STEPS.index(status) if status in ORDER_STEPS else 0
        if idx < status_idx:
            state = 'done'
        elif label == status:
            state = 'active'
        else:
            state = 'pending'
        steps.append({'label': label, 'state': state})
    return steps


# ── 1. INDEX / TRACK ORDER ────────────────────────────────────────────────────

def index(request):
    error        = None
    order_id_val = ''
    phone_val    = ''

    stats = {
        'total_orders':    ServiceOrder_db.objects.count(),
        'on_time_pct':     '98%',
        'happy_customers': Customer_db.objects.count(),
        'total_services':  ServiceOrder_db.objects.filter(order_status='Delivered').count(),
    }

    if request.method == 'POST':
        order_id_val = request.POST.get('order_id', '').strip()
        phone_val    = request.POST.get('phone', '').strip()

        if not order_id_val or not phone_val:
            error = 'Please enter both Order ID and Mobile Number.'
        else:
            order = ServiceOrder_db.objects.filter(order_id__iexact=order_id_val).first()
            if not order:
                error = f'No order found with ID "{order_id_val}". Please check and try again.'
            elif not order.customer or order.customer.phone not in [
                phone_val,
                phone_val.replace('+91', '').strip(),
                '+91' + phone_val.strip(),
            ]:
                error = 'Mobile number does not match this order. Please try again.'
            else:
                return redirect('order_detail', order_id=order.order_id)

    return render(request, 'index.html', {
        'error':    error,
        'order_id': order_id_val,
        'phone':    phone_val,
        'stats':    stats,
    })


# ── 2. ORDER DETAIL ───────────────────────────────────────────────────────────

def order_detail(request, order_id):
    order = ServiceOrder_db.objects.filter(
        order_id=order_id
    ).select_related('customer', 'store', 'collection_point', 'service__category').first()

    if not order:
        return redirect('index')

    customer = order.customer

    # Items from ServiceOrderItem_db
    items_qs = ServiceOrderItem_db.objects.filter(
        order=order
    ).select_related('service__category')

    items = []
    for item in items_qs:
        # Fetch existing review for this item
        existing_review = ServiceOrderReview_db.objects.filter(
            order=order,
            order_item=item,
            customer=customer,
        ).first()

        items.append({
            'id':              item.id,
            'service_name':    item.service.get_service_name_display() if item.service else '—',
            'category':        item.service.category.category_name if item.service and item.service.category else '—',
            'quantity':        item.quantity,
            'price':           item.price,
            'total':           item.total_price,
            'notes':           item.notes,
            'existing_review': existing_review,
        })

    # Fallback to single service FK if no items rows exist
    if not items and order.service:
        existing_review = ServiceOrderReview_db.objects.filter(
            order=order,
            order_item=None,
            customer=customer,
        ).first()

        items = [{
            'id':              None,
            'service_name':    order.service.get_service_name_display(),
            'category':        order.service.category.category_name if order.service.category else '—',
            'quantity':        1,
            'price':           order.service.service_price,
            'total':           order.service.service_price,
            'notes':           order.special_instructions,
            'existing_review': existing_review,
        }]

    steps        = build_steps(order)
    subtotal     = sum(i['total'] for i in items)
    transactions = PaymentTransaction_db.objects.filter(order=order).order_by('created_at')

    # Razorpay for balance payment
    razorpay_order_id = ''
    razorpay_key_id   = ''
    razorpay_amount   = 0
    balance           = order.balance_due

    if balance and balance > 0 and RAZORPAY_AVAILABLE:
        try:
            client   = get_razorpay_client()
            rz_order = client.order.create({
                'amount':          int(balance * 100),
                'currency':        'INR',
                'receipt':         order.order_id,
                'payment_capture': 1,
            })
            razorpay_order_id = rz_order['id']
            razorpay_key_id   = settings.RAZORPAY_KEY_ID
            razorpay_amount   = int(balance * 100)
        except Exception:
            pass

    payment_methods = [
        ('upi',  '📱', 'UPI'),
        ('cash', '💵', 'Cash'),
    ]

    return render(request, 'order_detail.html', {
        'order':             order,
        'customer':          customer,
        'items':             items,
        'subtotal':          subtotal,
        'steps':             steps,
        'transactions':      transactions,
        'payment_methods':   payment_methods,
        'razorpay_order_id': razorpay_order_id,
        'razorpay_key_id':   razorpay_key_id,
        'razorpay_amount':   razorpay_amount,
        'payment_success':   request.GET.get('payment_success', ''),
        'payment_error':     request.GET.get('payment_error', ''),
    })

# ── 3. RAZORPAY VERIFY ────────────────────────────────────────────────────────

@csrf_exempt
def razorpay_verify(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'POST required.'}, status=405)

    try:
        data          = json.loads(request.body)
        rz_payment_id = data.get('razorpay_payment_id', '')
        rz_order_id   = data.get('razorpay_order_id', '')
        rz_signature  = data.get('razorpay_signature', '')

        if not all([rz_payment_id, rz_order_id, rz_signature]):
            return JsonResponse({'success': False, 'message': 'Missing payment parameters.'}, status=400)

        if not verify_razorpay_sig(rz_order_id, rz_payment_id, rz_signature):
            return JsonResponse({'success': False, 'message': 'Payment verification failed.'}, status=400)

        client   = get_razorpay_client()
        rz_order = client.order.fetch(rz_order_id)
        receipt  = rz_order.get('receipt', '')

        order = ServiceOrder_db.objects.filter(order_id=receipt).first()
        if not order:
            return JsonResponse({'success': False, 'message': 'Order not found.'}, status=404)

        paid_amount = Decimal(str(rz_order.get('amount', 0))) / 100

        # Next transaction number
        last_txn    = PaymentTransaction_db.objects.filter(order=order).order_by('-transaction_no').first()
        next_txn_no = (last_txn.transaction_no + 1) if last_txn else 1

        # Determine payment type
        new_total_paid = order.amount_paid + paid_amount
        payment_type   = 'full' if new_total_paid >= order.grand_total else 'advance'

        PaymentTransaction_db.objects.create(
            order               = order,
            transaction_no      = next_txn_no,
            payment_type        = payment_type,
            payment_method      = 'upi',
            amount              = paid_amount,
            razorpay_payment_id = rz_payment_id,
            razorpay_order_id   = rz_order_id,
            paid_by             = order.customer.customer_name if order.customer else 'Customer',
        )

        # Update order payment status & advance_amount
        order.advance_amount = new_total_paid
        if new_total_paid >= order.grand_total:
            order.payment_status = 'Paid'
            order.advance_amount = order.grand_total
        else:
            order.payment_status = 'Advance'
        order.save()

        redirect_url = f'/order/{order.order_id}/?payment_success=Payment+of+₹{paid_amount}+received+successfully!'
        return JsonResponse({'success': True, 'redirect': redirect_url})

    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=500)


# ── 4. STATIC PAGES ───────────────────────────────────────────────────────────

def privacy_policy(request):
    return render(request, 'privacy_policy.html')

def terms_and_conditions(request):
    return render(request, 'terms_and_conditions.html')

def shipping_policy(request):
    return render(request, 'shipping_policy.html')

def return_refund_policy(request):
    return render(request, 'return_refund_policy.html')

def about_us(request):
    return render(request, 'about_us.html')


def contact_us(request):
    form_success = False
    form_error   = None
    form_data    = {}

    if request.method == 'POST':
        name    = request.POST.get('name', '').strip()
        phone   = request.POST.get('phone', '').strip()
        email   = request.POST.get('email', '').strip()
        subject = request.POST.get('subject', '').strip()
        message = request.POST.get('message', '').strip()

        form_data = {'name': name, 'phone': phone, 'email': email, 'subject': subject, 'message': message}

        if not all([name, phone, email, message]):
            form_error = 'All fields are required.'
        else:
            # TODO: send email / save to model
            form_success = True
            form_data    = {}

    return render(request, 'contact_us.html', {
        'form_success': form_success,
        'form_error':   form_error,
        'form_data':    form_data,
    })


def support(request):
    form_success = False
    form_error   = None
    form_data    = {}

    if request.method == 'POST':
        name    = request.POST.get('name',    '').strip()
        phone   = request.POST.get('phone',   '').strip()
        email   = request.POST.get('email',   '').strip()
        message = request.POST.get('message', '').strip()

        if not all([name, phone, email, message]):
            form_error = 'All fields are required.'
            form_data  = {'name': name, 'phone': phone, 'email': email, 'message': message}
        else:
            SupportMessage_db.objects.create(
                name=name, phone=phone, email=email, message=message
            )
            form_success = True

    return render(request, 'support.html', {
        'form_success': form_success,
        'form_error':   form_error,
        'form_data':    form_data,
    })



def submit_review(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'POST required'}, status=405)

    try:
        data        = json.loads(request.body)
        item_id     = data.get('item_id')
        order_id    = data.get('order_id')
        rating      = int(data.get('rating', 0))
        review_text = data.get('review_text', '').strip()

        if not (1 <= rating <= 5):
            return JsonResponse({'success': False, 'message': 'Rating must be between 1 and 5.'})

        order = ServiceOrder_db.objects.get(order_id=order_id)

        if order.order_status != 'Delivered':
            return JsonResponse({'success': False, 'message': 'Reviews only allowed for delivered orders.'})

        order_item = ServiceOrderItem_db.objects.get(id=item_id, order=order)

        review, created = ServiceOrderReview_db.objects.update_or_create(
            order=order,
            order_item=order_item,
            customer=order.customer,
            defaults={
                'rating':      rating,
                'review_text': review_text or None,
            }
        )

        msg = 'Review submitted!' if created else 'Review updated!'
        return JsonResponse({'success': True, 'message': msg})

    except ServiceOrder_db.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'Order not found.'}, status=404)
    except ServiceOrderItem_db.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'Item not found.'}, status=404)
    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=500)


def contact_us(request):
    form_success = False
    form_error   = None
    form_data    = {}

    if request.method == 'POST':
        name    = request.POST.get('name',    '').strip()
        phone   = request.POST.get('phone',   '').strip()
        email   = request.POST.get('email',   '').strip()
        subject = request.POST.get('subject', '').strip()
        message = request.POST.get('message', '').strip()

        if not all([name, phone, email, subject, message]):
            form_error = 'All fields are required.'
            form_data  = {
                'name': name, 'phone': phone,
                'email': email, 'subject': subject, 'message': message,
            }
        else:
            ContactEnquiry_db.objects.create(
                name=name, phone=phone, email=email,
                subject=subject, message=message,
            )
            form_success = True

    return render(request, 'contact_us.html', {
        'form_success': form_success,
        'form_error':   form_error,
        'form_data':    form_data,
    })
