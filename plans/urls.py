from django.urls import path

from . import views

app_name = 'plans'

urlpatterns = [
    path('', views.ProjectListView.as_view(), name='project-list'),
    path('new/', views.ProjectCreateView.as_view(), name='project-create'),
    path('<int:pk>/', views.ProjectDetailView.as_view(), name='project-detail'),
    path('<int:pk>/edit/', views.ProjectUpdateView.as_view(), name='project-update'),
    path('<int:pk>/delete/', views.ProjectDeleteView.as_view(), name='project-delete'),
    path('<int:project_pk>/plans/new/', views.PlanCreateView.as_view(), name='plan-create'),
    path('plan/<int:pk>/', views.PlanDetailView.as_view(), name='plan-detail'),
    path('plan/<int:pk>/edit/', views.PlanUpdateView.as_view(), name='plan-update'),
    path('plan/<int:pk>/delete/', views.PlanDeleteView.as_view(), name='plan-delete'),
    path('plan/<int:pk>/run-checks/', views.RunChecksView.as_view(), name='plan-run-checks'),
    path(
        'plan/<int:pk>/extract-text/',
        views.ExtractDrawingTextView.as_view(),
        name='plan-extract-text',
    ),
    path(
        'plan/<int:pk>/recognize-rooms/',
        views.RecognizeRoomsView.as_view(),
        name='plan-recognize-rooms',
    ),
    path(
        'plan/<int:pk>/auto-recognize-rooms/',
        views.AutoRecognizeRoomsView.as_view(),
        name='plan-auto-recognize-rooms',
    ),
    path(
        'plan/<int:pk>/annotated-image/',
        views.PlanAnnotatedImageView.as_view(),
        name='plan-annotated-image',
    ),
    path(
        'plan/<int:pk>/add-all-recognized-rooms/',
        views.AddAllRecognizedRoomsView.as_view(),
        name='plan-add-all-recognized-rooms',
    ),
    path('plan/<int:plan_pk>/rooms/new/', views.RoomCreateView.as_view(), name='room-create'),
    path('room/<int:pk>/edit/', views.RoomUpdateView.as_view(), name='room-update'),
    path('room/<int:pk>/delete/', views.RoomDeleteView.as_view(), name='room-delete'),
    path('plan/<int:plan_pk>/stairs/new/', views.StairCreateView.as_view(), name='stair-create'),
    path('stair/<int:pk>/edit/', views.StairUpdateView.as_view(), name='stair-update'),
    path('stair/<int:pk>/delete/', views.StairDeleteView.as_view(), name='stair-delete'),
    path('plan/<int:plan_pk>/garage/', views.GarageUpdateView.as_view(), name='garage-update'),
    path(
        'plan/<int:plan_pk>/insulation/',
        views.InsulationScheduleUpdateView.as_view(),
        name='insulation-update',
    ),
]
