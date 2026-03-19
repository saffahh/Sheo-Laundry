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
from decimal import Decimal, ROUND_HALF_UP
import json, hmac, hashlib

try:
    import razorpay
    RAZORPAY_AVAILABLE = True
except ImportError:
    RAZORPAY_AVAILABLE = False


# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────────────────────────────────────

RAZORPAY_FEE_RATE = Decimal('0.02')   # 2%
RAZORPAY_GST_RATE = Decimal('0.18')   # 18% on fee


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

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


def calculate_razorpay_fee(base_amount):
    amount      = Decimal(str(base_amount))
    fee         = (amount * RAZORPAY_FEE_RATE).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    gst_on_fee  = (fee * RAZORPAY_GST_RATE).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    grand_total = (amount + fee + gst_on_fee).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return fee, gst_on_fee, grand_total


# ─────────────────────────────────────────────────────────────────────────────
# 1. CP QR LANDING PAGE
# ─────────────────────────────────────────────────────────────────────────────

def cp_qr_landing(request, cp_code):
    cp = get_cp_from_code(cp_code)
    if not cp:
        return render(request, 'cp/cp_qr_invalid.html', {'cp_code': cp_code})
    return render(request, 'cp/cp_qr_landing.html', {'cp': cp, 'cp_code': cp_code})


# ─────────────────────────────────────────────────────────────────────────────
# 2. AJAX TAG LOOKUP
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
# 3. CUSTOMER PHONE LOOKUP (AJAX)
# ─────────────────────────────────────────────────────────────────────────────

def cp_customer_lookup(request):
    phone = request.GET.get('phone', '').strip()
    if len(phone) != 10 or not phone.isdigit():
        return JsonResponse({'found': False})

    customer = Customer_db.objects.filter(phone=phone).order_by('-created_at').first()
    if not customer:
        return JsonResponse({'found': False})

    order_count = ServiceOrder_db.objects.filter(customer=customer).count()

    # Get last order for delivery prefill
    last_order = ServiceOrder_db.objects.filter(
        customer=customer
    ).order_by('-created_at').first()

    return JsonResponse({
        'found':            True,
        'customer_name':    customer.customer_name,
        'email':            customer.email or '',
        'address':          customer.address or '',
        'order_count':      order_count,
        'delivery_city':    last_order.delivery_city    if last_order else '',
        'delivery_pincode': last_order.delivery_pincode if last_order else '',
        'delivery_address': last_order.delivery_address if last_order else '',
        'delivery_type':    last_order.delivery_type    if last_order else 'store',
    })


# ─────────────────────────────────────────────────────────────────────────────
# 4. RAZORPAY CREATE ORDER (AJAX)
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
# 5. NEW ORDER
# ─────────────────────────────────────────────────────────────────────────────

def cp_qr_new_order(request, cp_code):
    cp = get_cp_from_code(cp_code)
    if not cp:
        return render(request, 'cp/cp_qr_invalid.html', {'cp_code': cp_code})

    store      = cp.store
    services   = Service_db.objects.filter(status=True).select_related('category')
    categories = Category_db.objects.filter(status='active').order_by('category_name')
    tag_code   = request.GET.get('tag', '').strip() or request.POST.get('tag_code', '').strip()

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
            delivery_charge = Decimal(str(round(float(request.POST.get('delivery_charge', '150') or '150'), 2)))
        except ValueError:
            delivery_charge = Decimal('150.00')

        # ── Validation ────────────────────────────────────────────────────────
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

        # ── Verify Razorpay signature ─────────────────────────────────────────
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

        # ── Resolve customer & store ──────────────────────────────────────────
        if store:
            customer, _ = Customer_db.objects.get_or_create(
                store=store, phone=phone,
                defaults={'customer_name': customer_name, 'email': email, 'address': address}
            )
        else:
            fallback_store = Store_db.objects.filter(
                service_centre=cp.service_centre, status='active'
            ).first() if cp.service_centre else None

            if fallback_store:
                customer, _ = Customer_db.objects.get_or_create(
                    store=fallback_store, phone=phone,
                    defaults={'customer_name': customer_name, 'email': email, 'address': address}
                )
                store = fallback_store
            else:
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

        # ── Calculate totals with Razorpay fee ────────────────────────────────
        selected_services = Service_db.objects.filter(id__in=service_ids)
        services_subtotal = sum(Decimal(str(s.service_price)) for s in selected_services)
        base_total        = services_subtotal + delivery_charge

        rz_fee, rz_gst, grand_total = calculate_razorpay_fee(base_total)

        # ── Parse paid_now & enforce 50% minimum for advance ─────────────────
        try:
            paid_now = Decimal(str(round(float(advance_amount), 2)))
        except Exception:
            paid_now = grand_total

        paid_now = min(paid_now, grand_total)

        # ── SERVER-SIDE MINIMUM ADVANCE CHECK ────────────────────────────────
        if payment_type_p == 'advance':
            min_advance = (grand_total * Decimal('0.50')).quantize(
                Decimal('0.01'), rounding=ROUND_HALF_UP
            )
            if paid_now < min_advance:
                messages.error(
                    request,
                    f'Advance payment must be at least ₹{min_advance} '
                    f'(50% of ₹{grand_total}). You submitted ₹{paid_now}.'
                )
                return render(request, 'cp/cp_qr_new_order.html', {
                    'cp': cp, 'cp_code': cp_code, 'store': store,
                    'services': services, 'categories': categories,
                    'form_data': request.POST,
                    'selected_service_ids': [int(s) for s in service_ids if s.isdigit()],
                    'tag_code': tag_code_post,
                    'razorpay_key': settings.RAZORPAY_KEY_ID,
                })

        pay_status = 'Paid' if payment_type_p == 'full' or paid_now >= grand_total else 'Advance'

        # ── Create order ──────────────────────────────────────────────────────
        order = ServiceOrder_db.objects.create(
            store=store,
            customer=customer,
            collection_point=cp,
            order_type='collection_point',
            product_type=product_type,
            product_brand=product_brand,
            product_color=product_color,
            product_condition=product_condition,
            service=selected_services.first(),
            special_instructions=special_instructions,
            notes=(
                f'Services: ₹{services_subtotal} | Delivery: ₹{delivery_charge} | '
                f'Gateway Fee (2%): ₹{rz_fee} | GST on Fee (18%): ₹{rz_gst}'
            ),
            total_amount=grand_total,
            advance_amount=paid_now,
            order_status='Pending',
            payment_status=pay_status,
            delivery_type=delivery_type,
            delivery_city=delivery_city,
            delivery_address=delivery_address,
            delivery_pincode=delivery_pincode,
            delivery_charge=delivery_charge,
        )

        for svc in selected_services:
            ServiceOrderItem_db.objects.create(
                order=order, service=svc, price=svc.service_price, quantity=1
            )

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
            order=order,
            transaction_no=1,
            payment_type=payment_type_p,
            payment_method='upi',
            amount=paid_now,
            razorpay_payment_id=rz_payment_id,
            razorpay_order_id=rz_order_id,
            paid_by=customer_name,
        )

        for f in request.FILES.getlist('photos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='photo')
        for f in request.FILES.getlist('videos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='video')

        # ✅ FIX: Use 'Order Placed' — note shows services only, no payment details
        service_names = ', '.join(svc.get_service_name_display() for svc in selected_services)
        OrderStatusLog_db.objects.create(
            order          = order,
            order_status   = 'Order Placed',
            payment_status = pay_status,
            note           = f'Services: {service_names}.',
            updated_by     = cp.collection_point_name,
        )

        messages.success(request, f'Order {order.order_id} created & payment confirmed!')
        return redirect(f'/cp-scan/{cp_code}/order/{order.pk}/success/')

    return render(request, 'cp/cp_qr_new_order.html', {
        'cp':           cp,
        'cp_code':      cp_code,
        'store':        store,
        'services':     services,
        'categories':   categories,
        'tag_code':     tag_code,
        'razorpay_key': settings.RAZORPAY_KEY_ID,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 6. EDIT ORDER
# ─────────────────────────────────────────────────────────────────────────────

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

    # ✅ CP can only edit orders in Pending or Verified status
    # Once admin moves to Processing/Shipped/Delivered/Cancelled, CP cannot edit
    cp_editable_statuses = ('Pending', 'verified')
    if order.order_status not in cp_editable_statuses:
        return render(request, 'cp/cp_qr_edit_order.html', {
            'cp':          cp,
            'cp_code':     cp_code,
            'order':       order,
            'edit_blocked': True,
            'edit_blocked_reason': f'This order cannot be edited because it is currently "{order.get_order_status_display()}". Only Pending or Verified orders can be edited.',
        })

    services    = Service_db.objects.filter(status=True).select_related('category')
    categories  = Category_db.objects.filter(status='active').order_by('category_name')
    order_items = list(order.items.select_related('service', 'service__category'))
    current_service_ids = [item.service_id for item in order_items if item.service_id]

    total_paid  = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    balance_due = max(order.grand_total - total_paid, Decimal('0'))

    if request.method == 'POST':
        # Double-check edit is still allowed (guard against direct POST)
        if order.order_status not in cp_editable_statuses:
            messages.error(request, f'Order cannot be edited — current status: {order.get_order_status_display()}.')
            return redirect(f'/cp-scan/{cp_code}/order/{order.pk}/success/')

        payment_done  = request.POST.get('hid_payment_done', '0') == '1'
        rz_payment_id = request.POST.get('razorpay_payment_id', '').strip()
        rz_order_id   = request.POST.get('razorpay_order_id', '').strip()
        rz_signature  = request.POST.get('razorpay_signature', '').strip()
        skip_payment  = request.POST.get('hid_skip_payment', '0') == '1'

        # ── Update customer ───────────────────────────────────────────────────
        customer               = order.customer
        customer.customer_name = request.POST.get('customer_name', customer.customer_name).strip()
        customer.phone         = request.POST.get('phone', customer.phone).strip()
        customer.email         = request.POST.get('email', '').strip() or customer.email
        customer.address       = request.POST.get('address', '').strip() or customer.address
        customer.save()

        # ── Update basic order fields ─────────────────────────────────────────
        # ✅ Track if order was verified so we can reset and log it
        was_verified = order.order_status == 'verified'

        order.product_type         = request.POST.get('product_type', order.product_type).strip()
        order.product_brand        = request.POST.get('product_brand', '').strip() or None
        order.product_color        = request.POST.get('product_color', '').strip() or None
        order.product_condition    = request.POST.get('product_condition', '').strip() or None
        order.special_instructions = request.POST.get('special_instructions', '').strip() or None
        order.delivery_type        = request.POST.get('delivery_type', order.delivery_type)
        order.delivery_city        = request.POST.get('delivery_city', '').strip() or order.delivery_city
        order.delivery_address     = request.POST.get('delivery_address', '').strip() or None
        order.delivery_pincode     = request.POST.get('delivery_pincode', '').strip() or None
        order.delivery_charge      = Decimal('150.00')

        # ✅ Reset to Pending if admin had verified — details changed, needs re-verification
        if was_verified:
            order.order_status = 'Pending'

        # ── Update services & recalculate total with Razorpay fee ─────────────
        new_service_ids = request.POST.getlist('service_id')
        if new_service_ids:
            order.items.all().delete()
            new_services      = Service_db.objects.filter(id__in=new_service_ids)
            services_subtotal = sum(Decimal(str(s.service_price)) for s in new_services)
            base_total        = services_subtotal + order.delivery_charge
            rz_fee, rz_gst, grand_total = calculate_razorpay_fee(base_total)
            order.total_amount = grand_total
            order.service      = new_services.first()
            order.notes        = (
                f'Services: ₹{services_subtotal} | Delivery: ₹{order.delivery_charge} | '
                f'Gateway Fee (2%): ₹{rz_fee} | GST on Fee (18%): ₹{rz_gst}'
            )
            for svc in new_services:
                ServiceOrderItem_db.objects.create(
                    order=order, service=svc, price=svc.service_price, quantity=1
                )
        else:
            existing_subtotal = order.items.aggregate(t=Sum('price'))['t'] or Decimal('0')
            base_total        = existing_subtotal + order.delivery_charge
            rz_fee, rz_gst, grand_total = calculate_razorpay_fee(base_total)
            order.total_amount = grand_total
            order.notes        = (
                f'Services: ₹{existing_subtotal} | Delivery: ₹{order.delivery_charge} | '
                f'Gateway Fee (2%): ₹{rz_fee} | GST on Fee (18%): ₹{rz_gst}'
            )

        # ── Handle full balance payment ───────────────────────────────────────
        note_payment = ''
        if not skip_payment and payment_done and rz_payment_id:
            if not verify_razorpay_signature(rz_order_id, rz_payment_id, rz_signature):
                messages.error(
                    request,
                    'Payment verification failed. Order details saved but payment not recorded.'
                )
            else:
                current_paid    = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
                current_balance = max(order.total_amount - current_paid, Decimal('0'))

                if current_balance > Decimal('0'):
                    txn_no = order.transactions.count() + 1
                    PaymentTransaction_db.objects.create(
                        order               = order,
                        transaction_no      = txn_no,
                        payment_type        = 'full',
                        payment_method      = 'upi',
                        amount              = current_balance,
                        razorpay_payment_id = rz_payment_id,
                        razorpay_order_id   = rz_order_id,
                        paid_by             = customer.customer_name,
                    )
                    note_payment = f' | Full balance ₹{current_balance} paid via Razorpay ({rz_payment_id})'

        # ── Recalculate payment status ────────────────────────────────────────
        new_total_paid = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
        new_balance    = max(order.total_amount - new_total_paid, Decimal('0'))

        if new_balance == Decimal('0'):
            order.payment_status = 'Paid'
            order.advance_amount = order.total_amount
        elif new_total_paid > Decimal('0'):
            order.payment_status = 'Advance'
            order.advance_amount = new_total_paid

        # ✅ Save including order_status (reset to Pending if was verified)
        order.save(update_fields=[
            'customer', 'product_type', 'product_brand', 'product_color',
            'product_condition', 'special_instructions', 'delivery_type',
            'delivery_city', 'delivery_address', 'delivery_pincode',
            'delivery_charge', 'total_amount', 'service', 'notes',
            'payment_status', 'advance_amount', 'order_status',
        ])

        # ── Media uploads ─────────────────────────────────────────────────────
        for f in request.FILES.getlist('photos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='photo')
        for f in request.FILES.getlist('videos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='video')

        reset_note = ' | Reset to Pending — order edited after verification.' if was_verified else ''

        # ✅ FIX: Use 'Order Edited' so timeline shows it distinctly
        OrderStatusLog_db.objects.create(
            order          = order,
            order_status   = 'Order Edited',
            payment_status = order.payment_status,
            note           = (
                f'Order updated via CP ({cp.collection_point_name}){note_payment}. '
                f'Total recalculated with gateway fee.{reset_note}'
            ),
            updated_by     = cp.collection_point_name,
        )

        messages.success(request, f'Order {order.order_id} updated successfully!')
        return redirect(f'/cp-scan/{cp_code}/order/{order.pk}/success/')

    # ── GET ───────────────────────────────────────────────────────────────────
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
# 7. SUCCESS PAGE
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
        'cp':          cp,
        'cp_code':     cp_code,
        'order':       order,
        'total_paid':  total_paid,
        'balance_due': balance_due,
    })