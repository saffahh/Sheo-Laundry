from django.shortcuts import render
from django.shortcuts import render,redirect
from django.contrib.auth import authenticate,login
from django.contrib.auth.models import User
from django.contrib import messages


def index(request):
    return render(request, 'index.html')
    

def admin_login(request):
    if request.method == 'POST':
        u = request.POST.get('username')
        p = request.POST.get('password')
        user = authenticate(request, username=u, password=p)
        
        if user is not None:
            login(request, user)
            return redirect('admin_home')  # Redirect to your home page
        else:
            messages.error(request, "Invalid username or password.")
            
    return render(request, 'admin/admin_login.html') 

def admin_logout(request):
    del request.session['Adm_id']
    return redirect('/')





 

# Create your views here.
