import anthropic
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    UpdateView,
)

from .drawing_extraction import extract_drawing_text
from .forms import (
    GarageForm,
    InsulationScheduleForm,
    PlanForm,
    ProjectForm,
    RoomForm,
    StairForm,
)
from .geometry_recognition import (
    guess_room_type,
    recognize_all_floor_plan_pages,
    recognize_rooms,
)
from .models import Garage, InsulationSchedule, Plan, Project, Room, Stair
from .plan_visualization import render_annotated_page
from .rules import run_all_checks


class ProjectListView(LoginRequiredMixin, ListView):
    model = Project

    def get_queryset(self):
        return Project.objects.filter(owner=self.request.user)


class ProjectCreateView(LoginRequiredMixin, CreateView):
    model = Project
    form_class = ProjectForm

    def form_valid(self, form):
        form.instance.owner = self.request.user
        return super().form_valid(form)


class ProjectDetailView(LoginRequiredMixin, DetailView):
    model = Project

    def get_queryset(self):
        return Project.objects.filter(owner=self.request.user)


class ProjectUpdateView(LoginRequiredMixin, UpdateView):
    model = Project
    form_class = ProjectForm

    def get_queryset(self):
        return Project.objects.filter(owner=self.request.user)


class ProjectDeleteView(LoginRequiredMixin, DeleteView):
    model = Project
    success_url = reverse_lazy('plans:project-list')

    def get_queryset(self):
        return Project.objects.filter(owner=self.request.user)


class PlanCreateView(LoginRequiredMixin, CreateView):
    model = Plan
    form_class = PlanForm

    def dispatch(self, request, *args, **kwargs):
        self.project = get_object_or_404(Project, pk=kwargs['project_pk'], owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.project = self.project
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        return super().get_context_data(project=self.project, **kwargs)


class PlanDetailView(LoginRequiredMixin, DetailView):
    model = Plan

    def get_queryset(self):
        return Plan.objects.filter(project__owner=self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['garage'] = getattr(self.object, 'garage', None)
        ctx['insulation_schedule'] = getattr(self.object, 'insulation_schedule', None)
        ctx['recognized_rooms'] = [
            {**room, 'guessed_room_type': guess_room_type(room['label'])}
            for room in self.object.recognized_rooms
        ]
        ctx['recognized_pages'] = sorted(
            {r['page'] for r in self.object.recognized_rooms}
            | {o['page'] for o in self.object.recognized_openings}
        )
        return ctx


class PlanUpdateView(LoginRequiredMixin, UpdateView):
    model = Plan
    form_class = PlanForm

    def get_queryset(self):
        return Plan.objects.filter(project__owner=self.request.user)


class PlanDeleteView(LoginRequiredMixin, DeleteView):
    model = Plan

    def get_queryset(self):
        return Plan.objects.filter(project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:project-detail', kwargs={'pk': self.object.project_id})


class RunChecksView(LoginRequiredMixin, View):
    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        run_all_checks(plan)
        return redirect('plans:plan-detail', pk=plan.pk)


class ExtractDrawingTextView(LoginRequiredMixin, View):
    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        if plan.drawing_file:
            extract_drawing_text(plan)
        else:
            messages.error(request, 'Upload a drawing PDF before extracting text.')
        return redirect('plans:plan-detail', pk=plan.pk)


class RecognizeRoomsView(LoginRequiredMixin, View):
    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        if not plan.drawing_file:
            messages.error(request, 'Upload a drawing PDF before recognizing rooms.')
            return redirect('plans:plan-detail', pk=plan.pk)
        try:
            page_number = int(request.POST.get('page_number') or 1)
        except ValueError:
            page_number = 1
        try:
            recognize_rooms(plan, page_number=page_number)
        except (anthropic.APIError, ValueError) as exc:
            messages.error(request, f'Room recognition failed: {exc}')
        return redirect('plans:plan-detail', pk=plan.pk)


class AutoRecognizeRoomsView(LoginRequiredMixin, View):
    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        if not plan.drawing_file:
            messages.error(request, 'Upload a drawing PDF before recognizing rooms.')
            return redirect('plans:plan-detail', pk=plan.pk)
        try:
            results = recognize_all_floor_plan_pages(plan)
        except (anthropic.APIError, ValueError) as exc:
            messages.error(request, f'Auto-detect failed: {exc}')
        else:
            total_rooms = sum(len(rooms) for rooms in results.values())
            pages = ', '.join(str(p) for p in sorted(results))
            messages.success(
                request,
                f'Recognized {total_rooms} room(s) across {len(results)} '
                f'floor plan page(s): {pages}.',
            )
        return redirect('plans:plan-detail', pk=plan.pk)


class PlanAnnotatedImageView(LoginRequiredMixin, View):
    def get(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        try:
            page_number = int(request.GET.get('page', 1))
        except ValueError:
            return HttpResponseBadRequest('page must be an integer')
        try:
            png_bytes = render_annotated_page(plan, page_number)
        except ValueError as exc:
            return HttpResponseBadRequest(str(exc))
        return HttpResponse(png_bytes, content_type='image/png')


class RoomCreateView(LoginRequiredMixin, CreateView):
    model = Room
    form_class = RoomForm

    def dispatch(self, request, *args, **kwargs):
        self.plan = get_object_or_404(Plan, pk=kwargs['plan_pk'], project__owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        initial = super().get_initial()
        if 'label' in self.request.GET:
            initial['name'] = self.request.GET['label']
        room_type = self.request.GET.get('room_type')
        if room_type in Room.RoomType.values:
            initial['room_type'] = room_type
        return initial

    def form_valid(self, form):
        form.instance.plan = self.plan
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.plan.pk})

    def get_context_data(self, **kwargs):
        return super().get_context_data(plan=self.plan, **kwargs)


class RoomUpdateView(LoginRequiredMixin, UpdateView):
    model = Room
    form_class = RoomForm

    def get_queryset(self):
        return Room.objects.filter(plan__project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.object.plan_id})


class RoomDeleteView(LoginRequiredMixin, DeleteView):
    model = Room

    def get_queryset(self):
        return Room.objects.filter(plan__project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.object.plan_id})


class StairCreateView(LoginRequiredMixin, CreateView):
    model = Stair
    form_class = StairForm

    def dispatch(self, request, *args, **kwargs):
        self.plan = get_object_or_404(Plan, pk=kwargs['plan_pk'], project__owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.plan = self.plan
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.plan.pk})

    def get_context_data(self, **kwargs):
        return super().get_context_data(plan=self.plan, **kwargs)


class StairUpdateView(LoginRequiredMixin, UpdateView):
    model = Stair
    form_class = StairForm

    def get_queryset(self):
        return Stair.objects.filter(plan__project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.object.plan_id})


class StairDeleteView(LoginRequiredMixin, DeleteView):
    model = Stair

    def get_queryset(self):
        return Stair.objects.filter(plan__project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.object.plan_id})


class GarageUpdateView(LoginRequiredMixin, UpdateView):
    model = Garage
    form_class = GarageForm

    def dispatch(self, request, *args, **kwargs):
        self.plan = get_object_or_404(Plan, pk=kwargs['plan_pk'], project__owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        obj, _ = Garage.objects.get_or_create(plan=self.plan)
        return obj

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.plan.pk})


class InsulationScheduleUpdateView(LoginRequiredMixin, UpdateView):
    model = InsulationSchedule
    form_class = InsulationScheduleForm

    def dispatch(self, request, *args, **kwargs):
        self.plan = get_object_or_404(Plan, pk=kwargs['plan_pk'], project__owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        obj, _ = InsulationSchedule.objects.get_or_create(plan=self.plan)
        return obj

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.plan.pk})
