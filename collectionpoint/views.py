from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.contrib import messages
from urllib.parse import urlparse, parse_qs
from django.db.models import Sum
from django.views.decorators.csrf import csrf_exempt
from django.conf import settings

from app.models import (
    CollectionPoint_db, ServiceOrder_db, Scanner_db, Service_db,
    Category_db, Customer_db, ServiceOrderItem_db, ServiceOrderMedia_db,
    OrderStatusLog_db, PaymentTransaction_db, Store_db,
)
from decimal import Decimal
import json, hmac, hashlib

try:
    import razorpay
    RAZORPAY_AVAILABLE = True
except ImportError:
    RAZORPAY_AVAILABLE = False


# ── Helpers ───────────────────────────────────────────────────────────────────

def get_cp_from_code(cp_code):
    return CollectionPoint_db.objects.filter(
        collection_point_code=cp_code, is_active=True, status='active'
    ).first()


def get_razorpay_client():
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def verify_razorpay_signature(rz_order_id, rz_payment_id, rz_signature):
    try:
        msg      = f'{rz_order_id}|{rz_payment_id}'.encode()
        expected = hmac.new(
            settings.RAZORPAY_KEY_SECRET.encode(), msg, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, rz_signature)
    except Exception:
        return False


# ─────────────────────────────────────────────────────────────────────────────
# 1. CP QR LANDING PAGE  — /cp-scan/<cp_code>/
# ─────────────────────────────────────────────────────────────────────────────

def cp_qr_landing(request, cp_code):
    cp = get_cp_from_code(cp_code)
    if not cp:
        return render(request, 'cp/cp_qr_invalid.html', {'cp_code': cp_code})
    return render(request, 'cp/cp_qr_landing.html', {'cp': cp, 'cp_code': cp_code})


# ─────────────────────────────────────────────────────────────────────────────
# 2. AJAX TAG LOOKUP  — /cp-scan/<cp_code>/lookup/?tag=TAG-001
# ─────────────────────────────────────────────────────────────────────────────

def cp_qr_tag_lookup(request, cp_code):
    try:
        cp = get_cp_from_code(cp_code)
        if not cp:
            return JsonResponse({'status': 'error', 'message': 'Invalid collection point.'})

        raw = request.GET.get('tag', '').strip()
        if not raw:
            return JsonResponse({'status': 'error', 'message': 'No tag scanned.'})

        tag_code = raw
        if raw.startswith('http://') or raw.startswith('https://'):
            try:
                parsed    = urlparse(raw)
                qs_params = parse_qs(parsed.query)
                if 'barcode' in qs_params:
                    tag_code = qs_params['barcode'][0]
                else:
                    parts    = [p for p in parsed.path.split('/') if p]
                    tag_code = parts[-1] if parts else raw
            except Exception:
                tag_code = raw

        scanner = Scanner_db.objects.select_related('current_order').filter(
            scanner_label=tag_code
        ).first()

        if not scanner:
            return JsonResponse({'status': 'not_found', 'message': f'Tag "{tag_code}" not found.', 'tag': tag_code})

        if scanner.current_order:
            order = scanner.current_order
            return JsonResponse({
                'status':       'has_order',
                'order_id':     order.order_id,
                'customer':     order.customer.customer_name,
                'redirect_url': f'/cp-scan/{cp_code}/order/{order.pk}/edit/',
            })

        return JsonResponse({
            'status':       'available',
            'tag':          tag_code,
            'redirect_url': f'/cp-scan/{cp_code}/order/new/?tag={tag_code}',
        })

    except Exception as e:
        return JsonResponse({'status': 'error', 'message': f'Server error: {str(e)}'})


# ─────────────────────────────────────────────────────────────────────────────
# 3. CUSTOMER PHONE LOOKUP (AJAX)  — /cp-scan/customer-lookup/?phone=9876543210
#    Public endpoint — no login required.
#    Returns customer info if found in the same store, or {found: false}.
# ─────────────────────────────────────────────────────────────────────────────

def cp_customer_lookup(request):
    phone = request.GET.get('phone', '').strip()
    if len(phone) != 10 or not phone.isdigit():
        return JsonResponse({'found': False})

    # Search across all stores — match on phone number
    customer = Customer_db.objects.filter(phone=phone).order_by('-created_at').first()
    if not customer:
        return JsonResponse({'found': False})

    order_count = ServiceOrder_db.objects.filter(customer=customer).count()
    return JsonResponse({
        'found':         True,
        'customer_name': customer.customer_name,
        'email':         customer.email or '',
        'address':       customer.address or '',
        'order_count':   order_count,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 4. RAZORPAY CREATE ORDER (AJAX)  — /cp-scan/payment/create/
# ─────────────────────────────────────────────────────────────────────────────

@csrf_exempt
def cp_scan_payment_create(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required.'}, status=405)
    try:
        data         = json.loads(request.body)
        amount_paise = int(data.get('amount', 0))
        receipt      = str(data.get('receipt', 'cp_order'))[:40]

        if amount_paise <= 0:
            return JsonResponse({'error': 'Amount must be greater than zero.'}, status=400)

        client   = get_razorpay_client()
        rz_order = client.order.create({
            'amount':          amount_paise,
            'currency':        'INR',
            'receipt':         receipt,
            'payment_capture': 1,
        })
        return JsonResponse({
            'id':       rz_order['id'],
            'amount':   rz_order['amount'],
            'currency': rz_order['currency'],
            'key':      settings.RAZORPAY_KEY_ID,
        })
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


# ─────────────────────────────────────────────────────────────────────────────
# 5. NEW ORDER  — /cp-scan/<cp_code>/order/new/?tag=TAG-001
# ─────────────────────────────────────────────────────────────────────────────

# def cp_qr_new_order(request, cp_code):
#     cp = get_cp_from_code(cp_code)
#     if not cp:
#         return render(request, 'cp/cp_qr_invalid.html', {'cp_code': cp_code})

#     store = cp.store
#     if not store:
#         return render(request, 'cp/cp_qr_error.html', {
#             'cp': cp,
#             'message': 'This collection point is not linked to a store. Please contact your service centre.',
#         })

#     tag_code   = request.GET.get('tag', '').strip() or request.POST.get('tag_code', '').strip()
#     services   = Service_db.objects.filter(status=True).select_related('category')
#     categories = Category_db.objects.filter(status='active').order_by('category_name')

#     scanner = None
#     if tag_code:
#         scanner = Scanner_db.objects.filter(scanner_label=tag_code, status='available').first()
#         if not scanner:
#             existing = Scanner_db.objects.filter(scanner_label=tag_code).first()
#             if existing and existing.current_order:
#                 return redirect(f'/cp-scan/{cp_code}/order/{existing.current_order.pk}/edit/')
#             tag_code = ''

#     if request.method == 'POST':
#         customer_name        = request.POST.get('customer_name', '').strip()
#         phone                = request.POST.get('phone', '').strip()
#         email                = request.POST.get('email', '').strip() or None
#         address              = request.POST.get('address', '').strip() or None
#         product_type         = request.POST.get('product_type', '').strip()
#         product_brand        = request.POST.get('product_brand', '').strip() or None
#         product_color        = request.POST.get('product_color', '').strip() or None
#         product_condition    = request.POST.get('product_condition', '').strip() or None
#         service_ids          = request.POST.getlist('service_id')
#         special_instructions = request.POST.get('special_instructions', '').strip() or None
#         delivery_type        = request.POST.get('delivery_type', 'store')
#         delivery_city        = request.POST.get('delivery_city', '').strip() or None
#         delivery_address     = request.POST.get('delivery_address', '').strip() or None
#         tag_code_post        = request.POST.get('tag_code', '').strip()

#         # Payment fields
#         payment_done   = request.POST.get('hid_payment_done', '0') == '1'
#         payment_type_p = request.POST.get('hid_payment_type', 'full')
#         advance_amount = request.POST.get('hid_advance_amount', '0')
#         rz_payment_id  = request.POST.get('razorpay_payment_id', '').strip()
#         rz_order_id    = request.POST.get('razorpay_order_id', '').strip()
#         rz_signature   = request.POST.get('razorpay_signature', '').strip()

#         try:
#             delivery_charge = round(float(request.POST.get('delivery_charge', '0') or '0'), 2)
#         except ValueError:
#             delivery_charge = 0.0

#         # Validation
#         errors = []
#         if not customer_name: errors.append('Customer name is required.')
#         if not phone:         errors.append('Phone number is required.')
#         if not product_type:  errors.append('Category is required.')
#         if not service_ids:   errors.append('Please select at least one service.')
#         if not delivery_city: errors.append('City is required.')
#         if delivery_type == 'home' and not delivery_address:
#             errors.append('Delivery address is required for home delivery.')
#         if not payment_done:
#             errors.append('Online payment is required before placing the order.')

#         if errors:
#             for e in errors:
#                 messages.error(request, e)
#             return render(request, 'cp/cp_qr_new_order.html', {
#                 'cp': cp, 'cp_code': cp_code,
#                 'services': services, 'categories': categories,
#                 'form_data': request.POST,
#                 'selected_service_ids': [int(s) for s in service_ids if s.isdigit()],
#                 'tag_code': tag_code_post,
#                 'razorpay_key': settings.RAZORPAY_KEY_ID,
#             })

#         # Verify Razorpay signature
#         if not verify_razorpay_signature(rz_order_id, rz_payment_id, rz_signature):
#             messages.error(request, 'Payment verification failed. Please try again.')
#             return render(request, 'cp/cp_qr_new_order.html', {
#                 'cp': cp, 'cp_code': cp_code,
#                 'services': services, 'categories': categories,
#                 'form_data': request.POST,
#                 'selected_service_ids': [int(s) for s in service_ids if s.isdigit()],
#                 'tag_code': tag_code_post,
#                 'razorpay_key': settings.RAZORPAY_KEY_ID,
#             })

#         # Customer — get_or_create by store + phone
#         customer, _ = Customer_db.objects.get_or_create(
#             store=store, phone=phone,
#             defaults={'customer_name': customer_name, 'email': email, 'address': address}
#         )
#         customer.customer_name = customer_name
#         if email:   customer.email   = email
#         if address: customer.address = address
#         customer.save()

#         # Totals
#         selected_services = Service_db.objects.filter(id__in=service_ids)
#         subtotal  = sum(s.service_price for s in selected_services)
#         grand     = float(subtotal) + delivery_charge

#         try:
#             paid_now = round(float(advance_amount), 2)
#         except Exception:
#             paid_now = grand

#         paid_now   = min(paid_now, grand)
#         pay_status = 'Paid' if payment_type_p == 'full' or paid_now >= grand else 'Advance'

#         # Create order (no pickup_date / delivery_date)
#         order = ServiceOrder_db.objects.create(
#             store=store, customer=customer, collection_point=cp,
#             product_type=product_type, product_brand=product_brand,
#             product_color=product_color, product_condition=product_condition,
#             service=selected_services.first(),
#             special_instructions=special_instructions,
#             total_amount=Decimal(str(grand)),
#             advance_amount=Decimal(str(paid_now)),
#             order_status='Pending', payment_status=pay_status,
#             order_type='collection_point',
#             delivery_type=delivery_type, delivery_city=delivery_city,
#             delivery_address=delivery_address,
#             delivery_charge=Decimal(str(delivery_charge)),
#         )

#         # Order items
#         for svc in selected_services:
#             ServiceOrderItem_db.objects.create(
#                 order=order, service=svc, price=svc.service_price, quantity=1
#             )

#         # Link scanner tag
#         if tag_code_post:
#             sc_tag = Scanner_db.objects.filter(
#                 scanner_label=tag_code_post, status='available'
#             ).first()
#             if sc_tag:
#                 sc_tag.current_order = order
#                 sc_tag.status        = 'in_use'
#                 sc_tag.save()
#                 order.scanner            = sc_tag
#                 order.scanner_label_used = sc_tag.scanner_label
#                 order.scanner_code_used  = sc_tag.scanner_code
#                 order.save()

#         # Payment transaction
#         PaymentTransaction_db.objects.create(
#             order=order, transaction_no=1,
#             payment_type=payment_type_p, payment_method='upi',
#             amount=Decimal(str(paid_now)),
#             razorpay_payment_id=rz_payment_id,
#             razorpay_order_id=rz_order_id,
#             paid_by=customer_name,
#         )

#         # Media uploads — photos AND videos
#         for f in request.FILES.getlist('photos'):
#             ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='photo')
#         for f in request.FILES.getlist('videos'):
#             ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='video')

#         # Status log
#         OrderStatusLog_db.objects.create(
#             order=order, order_status='Pending', payment_status=pay_status,
#             note=(
#                 f'Order created via CP QR scan ({cp.collection_point_name}). '
#                 f'Payment: {pay_status} ₹{paid_now:.2f} via Razorpay ({rz_payment_id})'
#             ),
#             updated_by=cp.collection_point_name,
#         )

#         messages.success(request, f'Order {order.order_id} created & payment confirmed!')
#         return redirect(f'/cp-scan/{cp_code}/order/{order.pk}/success/')

#     return render(request, 'cp/cp_qr_new_order.html', {
#         'cp': cp, 'cp_code': cp_code,
#         'services': services, 'categories': categories,
#         'tag_code': tag_code, 'scanner': scanner,
#         'razorpay_key': settings.RAZORPAY_KEY_ID,
#     })
def cp_qr_new_order(request, cp_code):
    cp = get_cp_from_code(cp_code)
    if not cp:
        return render(request, 'cp/cp_qr_invalid.html', {'cp_code': cp_code})

    # ── Resolve store ──────────────────────────────────────────────────────────
    # CP may be:
    #   (a) linked to a Store  → use that store
    #   (b) independent (service_centre only) → store = None
    store = cp.store  # may be None for independent CPs

    services   = Service_db.objects.filter(status=True).select_related('category')
    categories = Category_db.objects.filter(status='active').order_by('category_name')

    tag_code = request.GET.get('tag', '').strip() or request.POST.get('tag_code', '').strip()

    if request.method == 'POST':
        customer_name        = request.POST.get('customer_name', '').strip()
        phone                = request.POST.get('phone', '').strip()
        email                = request.POST.get('email', '').strip() or None
        address              = request.POST.get('address', '').strip() or None
        product_type         = request.POST.get('product_type', '').strip()
        product_brand        = request.POST.get('product_brand', '').strip() or None
        product_color        = request.POST.get('product_color', '').strip() or None
        product_condition    = request.POST.get('product_condition', '').strip() or None
        service_ids          = request.POST.getlist('service_id')
        special_instructions = request.POST.get('special_instructions', '').strip() or None
        delivery_type        = request.POST.get('delivery_type', 'store')
        delivery_city        = request.POST.get('delivery_city', '').strip() or None
        delivery_address     = request.POST.get('delivery_address', '').strip() or None
        delivery_pincode     = request.POST.get('delivery_pincode', '').strip() or None
        tag_code_post        = request.POST.get('tag_code', '').strip()

        payment_done   = request.POST.get('hid_payment_done', '0') == '1'
        payment_type_p = request.POST.get('hid_payment_type', 'full')
        advance_amount = request.POST.get('hid_advance_amount', '0')
        rz_payment_id  = request.POST.get('razorpay_payment_id', '').strip()
        rz_order_id    = request.POST.get('razorpay_order_id', '').strip()
        rz_signature   = request.POST.get('razorpay_signature', '').strip()

        try:
            delivery_charge = round(float(request.POST.get('delivery_charge', '0') or '0'), 2)
        except ValueError:
            delivery_charge = 0.0

        errors = []
        if not customer_name: errors.append('Customer name is required.')
        if not phone:         errors.append('Phone number is required.')
        if not product_type:  errors.append('Category is required.')
        if not service_ids:   errors.append('Please select at least one service.')
        if delivery_type == 'home' and not delivery_address:
            errors.append('Delivery address is required for home delivery.')
        if not payment_done:
            errors.append('Online payment is required before placing the order.')

        if errors:
            for e in errors:
                messages.error(request, e)
            return render(request, 'cp/cp_qr_new_order.html', {
                'cp': cp, 'cp_code': cp_code, 'store': store,
                'services': services, 'categories': categories,
                'form_data': request.POST,
                'selected_service_ids': [int(s) for s in service_ids if s.isdigit()],
                'tag_code': tag_code_post,
                'razorpay_key': settings.RAZORPAY_KEY_ID,
            })

        if not verify_razorpay_signature(rz_order_id, rz_payment_id, rz_signature):
            messages.error(request, 'Payment verification failed. Please try again.')
            return render(request, 'cp/cp_qr_new_order.html', {
                'cp': cp, 'cp_code': cp_code, 'store': store,
                'services': services, 'categories': categories,
                'form_data': request.POST,
                'selected_service_ids': [int(s) for s in service_ids if s.isdigit()],
                'tag_code': tag_code_post,
                'razorpay_key': settings.RAZORPAY_KEY_ID,
            })

        # ── Customer — handle both store-linked and independent CPs ───────────
        if store:
            # Store-linked CP: customer belongs to that store
            customer, _ = Customer_db.objects.get_or_create(
                store=store, phone=phone,
                defaults={'customer_name': customer_name, 'email': email, 'address': address}
            )
        else:
            # Independent CP: find any existing customer by phone across all stores,
            # or create one under a "dummy" store linked to the service_centre.
            # Best practice: use the first store under this SC as a home store.
            fallback_store = Store_db.objects.filter(
                service_centre=cp.service_centre, status='active'
            ).first() if cp.service_centre else None

            if fallback_store:
                customer, _ = Customer_db.objects.get_or_create(
                    store=fallback_store, phone=phone,
                    defaults={'customer_name': customer_name, 'email': email, 'address': address}
                )
                # Use fallback store for order too so FK constraint is satisfied
                store = fallback_store
            else:
                # No store at all — this is a misconfiguration but handle gracefully
                messages.error(request, 'This collection point has no linked store or service centre. Please contact admin.')
                return render(request, 'cp/cp_qr_new_order.html', {
                    'cp': cp, 'cp_code': cp_code, 'store': None,
                    'services': services, 'categories': categories,
                    'tag_code': tag_code_post,
                    'razorpay_key': settings.RAZORPAY_KEY_ID,
                })

        customer.customer_name = customer_name
        if email:   customer.email   = email
        if address: customer.address = address
        customer.save()

        # ── Totals ─────────────────────────────────────────────────────────────
        selected_services = Service_db.objects.filter(id__in=service_ids)
        subtotal  = sum(s.service_price for s in selected_services)
        grand     = float(subtotal) + delivery_charge

        try:
            paid_now = round(float(advance_amount), 2)
        except Exception:
            paid_now = grand

        paid_now   = min(paid_now, grand)
        pay_status = 'Paid' if payment_type_p == 'full' or paid_now >= grand else 'Advance'

        # ── Create Order ───────────────────────────────────────────────────────
        order = ServiceOrder_db.objects.create(
            store=store,
            customer=customer,
            collection_point=cp,                    # always set for CP orders
            order_type='collection_point',          # CRITICAL: marks this as a CP order
            product_type=product_type,
            product_brand=product_brand,
            product_color=product_color,
            product_condition=product_condition,
            service=selected_services.first(),
            special_instructions=special_instructions,
            total_amount=Decimal(str(grand)),
            advance_amount=Decimal(str(paid_now)),
            order_status='Pending',
            payment_status=pay_status,
            delivery_type=delivery_type,
            delivery_city=delivery_city,
            delivery_address=delivery_address,
            delivery_pincode=delivery_pincode,
            delivery_charge=Decimal(str(delivery_charge)),
        )

        for svc in selected_services:
            ServiceOrderItem_db.objects.create(
                order=order, service=svc, price=svc.service_price, quantity=1
            )

        # ── Link scanner — create on the fly if not pre-registered ────────────
        if tag_code_post:
            sc_tag = Scanner_db.objects.filter(scanner_label=tag_code_post).first()
            if not sc_tag:
                sc_tag = Scanner_db.objects.create(
                    scanner_label=tag_code_post,
                    scanner_code=tag_code_post,
                    status='in_use',
                )
            if sc_tag.current_order is None:
                sc_tag.current_order = order
                sc_tag.status        = 'in_use'
                sc_tag.save()
            order.scanner            = sc_tag
            order.scanner_label_used = sc_tag.scanner_label
            order.scanner_code_used  = sc_tag.scanner_code
            order.save()

        PaymentTransaction_db.objects.create(
            order=order, transaction_no=1,
            payment_type=payment_type_p, payment_method='upi',
            amount=Decimal(str(paid_now)),
            razorpay_payment_id=rz_payment_id,
            razorpay_order_id=rz_order_id,
            paid_by=customer_name,
        )

        for f in request.FILES.getlist('photos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='photo')
        for f in request.FILES.getlist('videos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='video')

        OrderStatusLog_db.objects.create(
            order=order, order_status='Pending', payment_status=pay_status,
            note=(
                f'Order created via {"independent " if not cp.store else ""}CP QR scan '
                f'({cp.collection_point_name}). '
                f'Payment: {pay_status} ₹{paid_now:.2f} via Razorpay ({rz_payment_id})'
            ),
            updated_by=cp.collection_point_name,
        )

        messages.success(request, f'Order {order.order_id} created & payment confirmed!')
        return redirect(f'/cp-scan/{cp_code}/order/{order.pk}/success/')

    return render(request, 'cp/cp_qr_new_order.html', {
        'cp': cp, 'cp_code': cp_code, 'store': store,
        'services': services, 'categories': categories,
        'tag_code': tag_code,
        'razorpay_key': settings.RAZORPAY_KEY_ID,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 6. EDIT ORDER  — /cp-scan/<cp_code>/order/<pk>/edit/
# ─────────────────────────────────────────────────────────────────────────────

# def cp_qr_edit_order(request, cp_code, pk):
#     cp = get_cp_from_code(cp_code)
#     if not cp:
#         return render(request, 'cp/cp_qr_invalid.html', {'cp_code': cp_code})

#     order = get_object_or_404(
#         ServiceOrder_db.objects
#         .select_related('customer', 'store', 'service')
#         .prefetch_related('items__service__category', 'media', 'transactions', 'status_logs'),
#         pk=pk
#     )

#     services    = Service_db.objects.filter(status=True).select_related('category')
#     categories  = Category_db.objects.filter(status='active').order_by('category_name')
#     order_items = list(order.items.select_related('service', 'service__category'))
#     current_service_ids = [item.service_id for item in order_items if item.service_id]

#     total_paid  = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
#     balance_due = max(order.grand_total - total_paid, Decimal('0'))

#     if request.method == 'POST':
#         payment_done   = request.POST.get('hid_payment_done', '0') == '1'
#         payment_type_p = request.POST.get('hid_payment_type', 'full')
#         advance_amount = request.POST.get('hid_advance_amount', '0')
#         rz_payment_id  = request.POST.get('razorpay_payment_id', '').strip()
#         rz_order_id    = request.POST.get('razorpay_order_id', '').strip()
#         rz_signature   = request.POST.get('razorpay_signature', '').strip()
#         skip_payment   = request.POST.get('hid_skip_payment', '0') == '1'

#         # Update customer
#         customer               = order.customer
#         customer.customer_name = request.POST.get('customer_name', customer.customer_name).strip()
#         customer.phone         = request.POST.get('phone', customer.phone).strip()
#         customer.email         = request.POST.get('email', '').strip() or customer.email
#         customer.address       = request.POST.get('address', '').strip() or customer.address
#         customer.save()

#         # Update order fields (no pickup_date / delivery_date)
#         order.product_type         = request.POST.get('product_type', order.product_type).strip()
#         order.product_brand        = request.POST.get('product_brand', '').strip() or None
#         order.product_color        = request.POST.get('product_color', '').strip() or None
#         order.product_condition    = request.POST.get('product_condition', '').strip() or None
#         order.special_instructions = request.POST.get('special_instructions', '').strip() or None
#         order.delivery_type        = request.POST.get('delivery_type', order.delivery_type)
#         order.delivery_city        = request.POST.get('delivery_city', '').strip() or order.delivery_city
#         order.delivery_address     = request.POST.get('delivery_address', '').strip() or None

#         try:
#             order.delivery_charge = Decimal(
#                 str(float(request.POST.get('delivery_charge', '0') or '0'))
#             )
#         except Exception:
#             pass

#         # Update services
#         new_service_ids = request.POST.getlist('service_id')
#         if new_service_ids:
#             order.items.all().delete()
#             new_services      = Service_db.objects.filter(id__in=new_service_ids)
#             subtotal          = sum(s.service_price for s in new_services)
#             order.total_amount = Decimal(str(float(subtotal) + float(order.delivery_charge)))
#             order.service      = new_services.first()
#             for svc in new_services:
#                 ServiceOrderItem_db.objects.create(
#                     order=order, service=svc, price=svc.service_price, quantity=1
#                 )

#         # Handle additional payment
#         note_payment = ''
#         if payment_done and not skip_payment and rz_payment_id:
#             if not verify_razorpay_signature(rz_order_id, rz_payment_id, rz_signature):
#                 messages.error(
#                     request,
#                     'Payment verification failed. Order details saved but payment not recorded.'
#                 )
#             else:
#                 try:
#                     paid_now = round(float(advance_amount), 2)
#                 except Exception:
#                     paid_now = 0.0

#                 if paid_now > 0:
#                     txn_no = order.transactions.count() + 1
#                     PaymentTransaction_db.objects.create(
#                         order=order, transaction_no=txn_no,
#                         payment_type=payment_type_p, payment_method='upi',
#                         amount=Decimal(str(paid_now)),
#                         razorpay_payment_id=rz_payment_id,
#                         razorpay_order_id=rz_order_id,
#                         paid_by=customer.customer_name,
#                     )
#                     new_total_paid = (
#                         order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
#                     ) + Decimal(str(paid_now))

#                     if new_total_paid >= order.total_amount:
#                         order.payment_status = 'Paid'
#                         order.advance_amount = order.total_amount
#                     else:
#                         order.payment_status = 'Advance'
#                         order.advance_amount = new_total_paid

#                     note_payment = f' | Payment: ₹{paid_now:.2f} via Razorpay ({rz_payment_id})'

#         order.save()

#         # Media uploads — photos AND videos
#         for f in request.FILES.getlist('photos'):
#             ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='photo')
#         for f in request.FILES.getlist('videos'):
#             ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='video')

#         # Status log
#         OrderStatusLog_db.objects.create(
#             order=order, order_status=order.order_status,
#             payment_status=order.payment_status,
#             note=f'Order updated via CP QR scan ({cp.collection_point_name}){note_payment}',
#             updated_by=cp.collection_point_name,
#         )

#         messages.success(request, f'Order {order.order_id} updated successfully!')
#         return redirect(f'/cp-scan/{cp_code}/order/{order.pk}/success/')

#     return render(request, 'cp/cp_qr_edit_order.html', {
#         'cp': cp, 'cp_code': cp_code,
#         'order': order, 'order_items': order_items,
#         'current_service_ids': current_service_ids,
#         'services': services, 'categories': categories,
#         'total_paid': total_paid, 'balance_due': balance_due,
#         'razorpay_key': settings.RAZORPAY_KEY_ID,
#     })

def cp_qr_edit_order(request, cp_code, pk):
    cp = get_cp_from_code(cp_code)
    if not cp:
        return render(request, 'cp/cp_qr_invalid.html', {'cp_code': cp_code})

    order = get_object_or_404(
        ServiceOrder_db.objects
        .select_related('customer', 'store', 'service')
        .prefetch_related('items__service__category', 'media', 'transactions', 'status_logs'),
        pk=pk
    )

    services    = Service_db.objects.filter(status=True).select_related('category')
    categories  = Category_db.objects.filter(status='active').order_by('category_name')
    order_items = list(order.items.select_related('service', 'service__category'))
    current_service_ids = [item.service_id for item in order_items if item.service_id]

    total_paid  = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    balance_due = max(order.grand_total - total_paid, Decimal('0'))

    if request.method == 'POST':
        payment_done   = request.POST.get('hid_payment_done', '0') == '1'
        payment_type_p = request.POST.get('hid_payment_type', 'full')
        advance_amount = request.POST.get('hid_advance_amount', '0')
        rz_payment_id  = request.POST.get('razorpay_payment_id', '').strip()
        rz_order_id    = request.POST.get('razorpay_order_id', '').strip()
        rz_signature   = request.POST.get('razorpay_signature', '').strip()
        skip_payment   = request.POST.get('hid_skip_payment', '0') == '1'

        # ── Update customer ────────────────────────────────────────────────────
        customer               = order.customer
        customer.customer_name = request.POST.get('customer_name', customer.customer_name).strip()
        customer.phone         = request.POST.get('phone', customer.phone).strip()
        customer.email         = request.POST.get('email', '').strip() or customer.email
        customer.address       = request.POST.get('address', '').strip() or customer.address
        customer.save()

        # ── Update basic order fields ──────────────────────────────────────────
        order.product_type         = request.POST.get('product_type', order.product_type).strip()
        order.product_brand        = request.POST.get('product_brand', '').strip() or None
        order.product_color        = request.POST.get('product_color', '').strip() or None
        order.product_condition    = request.POST.get('product_condition', '').strip() or None
        order.special_instructions = request.POST.get('special_instructions', '').strip() or None
        order.delivery_type        = request.POST.get('delivery_type', order.delivery_type)
        order.delivery_city        = request.POST.get('delivery_city', '').strip() or order.delivery_city
        order.delivery_address     = request.POST.get('delivery_address', '').strip() or None
        order.delivery_pincode     = request.POST.get('delivery_pincode', '').strip() or None 

        # ── Delivery charge — always fixed at 150 ─────────────────────────────
        order.delivery_charge = Decimal('150.00')

        # ── Update services & recalculate total ───────────────────────────────
        new_service_ids = request.POST.getlist('service_id')
        if new_service_ids:
            order.items.all().delete()
            new_services = Service_db.objects.filter(id__in=new_service_ids)

            # ✅ FIX: calculate subtotal FIRST, then add delivery charge
            services_subtotal  = sum(Decimal(str(s.service_price)) for s in new_services)
            order.total_amount = services_subtotal + order.delivery_charge
            order.service      = new_services.first()

            for svc in new_services:
                ServiceOrderItem_db.objects.create(
                    order=order, service=svc, price=svc.service_price, quantity=1
                )
        else:
            # No service change — still re-verify total is consistent
            existing_subtotal  = order.items.aggregate(
                t=Sum('price')
            )['t'] or Decimal('0')
            order.total_amount = existing_subtotal + order.delivery_charge

        # ── Handle payment ─────────────────────────────────────────────────────
        note_payment = ''

        if not skip_payment and payment_done and rz_payment_id:
            if not verify_razorpay_signature(rz_order_id, rz_payment_id, rz_signature):
                messages.error(
                    request,
                    'Payment verification failed. Order details saved but payment not recorded.'
                )
            else:
                try:
                    paid_now = round(float(advance_amount), 2)
                except Exception:
                    paid_now = 0.0

                if paid_now > 0:
                    txn_no = order.transactions.count() + 1
                    PaymentTransaction_db.objects.create(
                        order=order,
                        transaction_no=txn_no,
                        payment_type=payment_type_p,
                        payment_method='upi',
                        amount=Decimal(str(paid_now)),
                        razorpay_payment_id=rz_payment_id,
                        razorpay_order_id=rz_order_id,
                        paid_by=customer.customer_name,
                    )
                    note_payment = f' | Payment: ₹{paid_now:.2f} via Razorpay ({rz_payment_id})'

        # ── ✅ FIX: Recalculate payment status from ALL transactions ──────────
        # Always recalculate after any change so status stays accurate
        new_total_paid = order.transactions.aggregate(
            t=Sum('amount')
        )['t'] or Decimal('0')

        # If payment was just made, add it (transaction already created above)
        # new_total_paid already includes the new transaction if created

        new_balance = max(order.total_amount - new_total_paid, Decimal('0'))

        if new_balance == Decimal('0'):
            order.payment_status = 'Paid'
            order.advance_amount = order.total_amount
        elif new_total_paid > Decimal('0'):
            order.payment_status = 'Advance'
            order.advance_amount = new_total_paid
        else:
            order.payment_status = order.payment_status  # keep existing if no payment made

        order.save()

        # ── Media uploads ──────────────────────────────────────────────────────
        for f in request.FILES.getlist('photos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='photo')
        for f in request.FILES.getlist('videos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='video')

        # ── Status log ─────────────────────────────────────────────────────────
        OrderStatusLog_db.objects.create(
            order=order,
            order_status=order.order_status,
            payment_status=order.payment_status,
            note=f'Order updated via CP QR scan ({cp.collection_point_name}){note_payment}',
            updated_by=cp.collection_point_name,
        )

        messages.success(request, f'Order {order.order_id} updated successfully!')
        return redirect(f'/cp-scan/{cp_code}/order/{order.pk}/success/')

    return render(request, 'cp/cp_qr_edit_order.html', {
        'cp':                  cp,
        'cp_code':             cp_code,
        'order':               order,
        'order_items':         order_items,
        'current_service_ids': current_service_ids,
        'services':            services,
        'categories':          categories,
        'total_paid':          total_paid,
        'balance_due':         balance_due,
        'razorpay_key':        settings.RAZORPAY_KEY_ID,
    })
# ─────────────────────────────────────────────────────────────────────────────
# 7. SUCCESS PAGE  — /cp-scan/<cp_code>/order/<pk>/success/
# ─────────────────────────────────────────────────────────────────────────────

def cp_qr_success(request, cp_code, pk):
    cp    = get_cp_from_code(cp_code)
    order = get_object_or_404(
        ServiceOrder_db.objects
        .select_related('customer', 'store')
        .prefetch_related('items__service', 'transactions'),
        pk=pk
    )
    total_paid  = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    balance_due = max(order.grand_total - total_paid, Decimal('0'))
    return render(request, 'cp/cp_qr_success.html', {
        'cp': cp, 'cp_code': cp_code, 'order': order,
        'total_paid': total_paid, 'balance_due': balance_due,
    })