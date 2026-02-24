import random
import string
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from app.models import * 
from .utils import generate_manager_id, generate_centre_code, generate_username, generate_password

def home(request):
    return render(request, 'admin/admin_home.html')



# ─────────────────────────────────────────────
# LIST MANAGERS
# ─────────────────────────────────────────────
def managers_list(request):
    managers = Managers_db.objects.filter(is_active=True).order_by('-created_at')
    return render(request, 'admin/admin_managers.html', {'managers': managers})


# ─────────────────────────────────────────────
# ADD MANAGER
# ─────────────────────────────────────────────
def add_manager(request):
    if request.method == 'POST':
        full_name       = request.POST.get('full_name', '').strip()
        email           = request.POST.get('email', '').strip()
        phone           = request.POST.get('phone', '').strip()
        date_of_birth   = request.POST.get('date_of_birth') or None
        permissions     = ', '.join(request.POST.getlist('permissions'))

        # Validation
        if not full_name or not email or not phone:
            messages.error(request, 'Name, email and phone are required.')
            return redirect('managers_list')

        if Managers_db.objects.filter(email=email).exists():
            messages.error(request, 'A manager with this email already exists.')
            return redirect('managers_list')

        # Auto-generate credentials
        username = generate_username(full_name)
        password = generate_password()

        # Ensure username is unique
        while Managers_db.objects.filter(username=username).exists():
            username = generate_username(full_name)

        Managers_db.objects.create(
            manager_id    = generate_manager_id(),
            username      = username,
            password      = password,          # store plain for copy-credential feature
            full_name     = full_name,
            email         = email,
            phone         = phone,
            date_of_birth = date_of_birth,
            permissions   = permissions,
        )

        messages.success(request, f'Manager "{full_name}" created successfully.')
        return redirect('managers_list')

    return redirect('managers_list')


# ─────────────────────────────────────────────
# UPDATE MANAGER
# ─────────────────────────────────────────────
def update_manager(request, manager_id):
    manager = get_object_or_404(Managers_db, id=manager_id)

    if request.method == 'POST':
        full_name   = request.POST.get('full_name', '').strip()
        email       = request.POST.get('email', '').strip()
        permissions = ', '.join(request.POST.getlist('permissions'))

        if not full_name or not email:
            messages.error(request, 'Name and email are required.')
            return redirect('managers_list')

        # Check email uniqueness excluding current manager
        if Managers_db.objects.filter(email=email).exclude(id=manager_id).exists():
            messages.error(request, 'Another manager already uses this email.')
            return redirect('managers_list')

        manager.full_name   = full_name
        manager.email       = email
        manager.permissions = permissions
        manager.save()

        messages.success(request, f'Manager "{full_name}" updated successfully.')
        return redirect('managers_list')

    return redirect('managers_list')


# ─────────────────────────────────────────────
# DELETE MANAGER  (soft delete)
# ─────────────────────────────────────────────
def delete_manager(request, manager_id):
    manager = get_object_or_404(Managers_db, id=manager_id)
    manager.is_active = False
    manager.status    = 'inactive'
    manager.save()
    messages.success(request, f'Manager "{manager.full_name}" has been removed.')
    return redirect('managers_list')


# ------------------------------------------
# SERVICE CENTER
# -----------------------------------------


# LIST
def service_centres_list(request):
    service_centres = ServiceCentre_db.objects.filter(is_active=True).order_by('-created_at')
    return render(request, 'admin/admin_service_center.html', {'service_centres': service_centres})



# ADD
def add_service_centre(request):
    if request.method == 'POST':
        operator_full_name  = request.POST.get('operator_full_name', '').strip()
        operator_email      = request.POST.get('operator_email', '').strip()
        operator_phone      = request.POST.get('operator_phone', '').strip()
        service_centre_name = request.POST.get('service_centre_name', '').strip()
        location            = request.POST.get('location', '').strip()
        address             = request.POST.get('address', '').strip()

        if not all([operator_full_name, operator_email, operator_phone, service_centre_name, location]):
            messages.error(request, 'All required fields must be filled.')
            return redirect('service_centres_list')

        if ServiceCentre_db.objects.filter(operator_email=operator_email).exists():
            messages.error(request, 'A service centre with this email already exists.')
            return redirect('service_centres_list')

        username = generate_username(operator_full_name)
        while ServiceCentre_db.objects.filter(username=username).exists():
            username = generate_username(operator_full_name)

        password = generate_password()

        ServiceCentre_db.objects.create(
            service_centre_code = generate_centre_code(),
            username            = username,
            password            = password,
            operator_full_name  = operator_full_name,
            operator_email      = operator_email,
            operator_phone      = operator_phone,
            service_centre_name = service_centre_name,
            location            = location,
            address             = address,
        )

        messages.success(request, 'Service centre created successfully.')
        return redirect('service_centres_list')

    return redirect('service_centres_list')


# UPDATE
def update_service_centre(request, centre_id):
    centre = get_object_or_404(ServiceCentre_db, id=centre_id)

    if request.method == 'POST':
        operator_full_name  = request.POST.get('operator_full_name', '').strip()
        operator_email      = request.POST.get('operator_email', '').strip()
        operator_phone      = request.POST.get('operator_phone', '').strip()
        service_centre_name = request.POST.get('service_centre_name', '').strip()
        location            = request.POST.get('location', '').strip()
        address             = request.POST.get('address', '').strip()
        status              = request.POST.get('status', 'active')

        if not all([operator_full_name, operator_email, operator_phone, service_centre_name, location]):
            messages.error(request, 'All required fields must be filled.')
            return redirect('service_centres_list')

        if ServiceCentre_db.objects.filter(operator_email=operator_email).exclude(id=centre_id).exists():
            messages.error(request, 'Another service centre already uses this email.')
            return redirect('service_centres_list')

        centre.operator_full_name  = operator_full_name
        centre.operator_email      = operator_email
        centre.operator_phone      = operator_phone
        centre.service_centre_name = service_centre_name
        centre.location            = location
        centre.address             = address
        centre.status              = status
        centre.save()

        messages.success(request, 'Service centre updated successfully.')
        return redirect('service_centres_list')

    return redirect('service_centres_list')


# DELETE (soft)
def delete_service_centre(request, centre_id):
    centre = get_object_or_404(ServiceCentre_db, id=centre_id)
    centre.is_active = False
    centre.status = 'inactive'
    centre.save()
    messages.success(request, f'Service centre "{centre.service_centre_name}" has been removed.')
    return redirect('service_centres_list')

# -------------------------------
# CATEGORIES
# --------------------------------

def categories_list(request):
    categories = Category_db.objects.all().order_by('-created_on')
    return render(request, 'admin/admin_categories.html', {'categories': categories})


def add_category(request):
    if request.method == 'POST':
        category_name = request.POST.get('category_name', '').strip()
        category_code = request.POST.get('category_code', '').strip()

        if not category_name or not category_code:
            messages.error(request, 'All fields are required.')
            return redirect('categories_list')

        if Category_db.objects.filter(category_name__iexact=category_name).exists():
            messages.error(request, 'A category with this name already exists.')
            return redirect('categories_list')

        if Category_db.objects.filter(category_code__iexact=category_code).exists():
            messages.error(request, 'A category with this code already exists.')
            return redirect('categories_list')

        Category_db.objects.create(
            category_name=category_name,
            category_code=category_code,
        )

        messages.success(request, 'Category created successfully.')
        return redirect('categories_list')

    return redirect('categories_list')


def update_category(request, category_id):
    category = get_object_or_404(Category_db, id=category_id)

    if request.method == 'POST':
        category_name = request.POST.get('category_name', '').strip()
        category_code = request.POST.get('category_code', '').strip()
        status        = request.POST.get('status', 'active')

        if not category_name or not category_code:
            messages.error(request, 'All fields are required.')
            return redirect('categories_list')

        if Category_db.objects.filter(category_name__iexact=category_name).exclude(id=category_id).exists():
            messages.error(request, 'Another category with this name already exists.')
            return redirect('categories_list')

        if Category_db.objects.filter(category_code__iexact=category_code).exclude(id=category_id).exists():
            messages.error(request, 'Another category with this code already exists.')
            return redirect('categories_list')

        # Reset slug so model regenerates it from new name
        category.category_name = category_name
        category.category_code = category_code
        category.status        = status
        category.slug          = ''
        category.save()

        messages.success(request, 'Category updated successfully.')
        return redirect('categories_list')

    return redirect('categories_list')


def delete_category(request, category_id):
    category = get_object_or_404(Category_db, id=category_id)
    category.delete()
    messages.success(request, f'Category "{category.category_name}" has been deleted.')
    return redirect('categories_list')



# ------------------------
# SERVICES
# -------------------------


def services_list(request):
    services   = Service_db.objects.select_related('category').order_by('-created_at')
    categories = Category_db.objects.filter(status='active')
    return render(request, 'admin/admin_create_services.html', {'services': services, 'categories': categories})


def add_service(request):
    if request.method == 'POST':
        service_name        = request.POST.get('service_name', '').strip()
        category_id         = request.POST.get('category', '').strip()
        service_price       = request.POST.get('service_price', '').strip()
        estimated_time      = request.POST.get('estimated_time', '').strip()
        service_description = request.POST.get('service_description', '').strip()

        if not all([service_name, category_id, service_price, estimated_time, service_description]):
            messages.error(request, 'All fields are required.')
            return redirect('services_list')

        category = get_object_or_404(Category_db, id=category_id)

        if Service_db.objects.filter(service_name=service_name, category=category).exists():
            messages.error(request, 'This service already exists under the selected category.')
            return redirect('services_list')

        Service_db.objects.create(
            service_name        = service_name,
            category            = category,
            service_price       = service_price,
            estimated_time      = estimated_time,
            service_description = service_description,
        )

        messages.success(request, 'Service created successfully.')
        return redirect('services_list')

    return redirect('services_list')


def update_service(request, service_id):
    service = get_object_or_404(Service_db, id=service_id)

    if request.method == 'POST':
        service_name        = request.POST.get('service_name', '').strip()
        category_id         = request.POST.get('category', '').strip()
        service_price       = request.POST.get('service_price', '').strip()
        estimated_time      = request.POST.get('estimated_time', '').strip()
        service_description = request.POST.get('service_description', '').strip()
        status              = request.POST.get('status') == 'true'

        if not all([service_name, category_id, service_price, estimated_time, service_description]):
            messages.error(request, 'All fields are required.')
            return redirect('services_list')

        category = get_object_or_404(Category_db, id=category_id)

        if Service_db.objects.filter(
            service_name=service_name, category=category
        ).exclude(id=service_id).exists():
            messages.error(request, 'This service already exists under the selected category.')
            return redirect('services_list')

        service.service_name        = service_name
        service.category            = category
        service.service_price       = service_price
        service.estimated_time      = estimated_time
        service.service_description = service_description
        service.status              = status
        service.save()

        messages.success(request, 'Service updated successfully.')
        return redirect('services_list')

    return redirect('services_list')


def delete_service(request, service_id):
    service = get_object_or_404(Service_db, id=service_id)
    service.delete()
    messages.success(request, f'Service "{service.get_service_name_display()}" has been deleted.')
    return redirect('services_list')

def view_service(request, service_id):
    service    = get_object_or_404(Service_db, id=service_id)
    categories = Category_db.objects.filter(status='active')
    return render(request, 'admin/admin_service_detail.html', {'service': service, 'categories': categories})



# Create your views here.
