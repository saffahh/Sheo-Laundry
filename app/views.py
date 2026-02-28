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





 

# Create your views here.
