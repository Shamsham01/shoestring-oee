from django.urls import path

from . import views

urlpatterns = [
    path("learning/jobs/<uuid:job_id>/", views.JobLearningView.as_view(), name="learning-job"),
    path("learning/rework-time/start/", views.ReworkTimeStartView.as_view(),
         name="learning-rework-start"),
    path("learning/rework-time/end/", views.ReworkTimeEndView.as_view(),
         name="learning-rework-end"),
    path("learning/review/", views.LearningReviewView.as_view(), name="learning-review"),
    path("learning/observations/<uuid:observation_id>/review/",
         views.ObservationReviewView.as_view(), name="learning-observation-review"),
    path("learning/proposals/<uuid:proposal_id>/approve/",
         views.ProposalApproveView.as_view(), name="learning-proposal-approve"),
]
