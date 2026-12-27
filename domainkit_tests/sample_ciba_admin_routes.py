"""The sign-in approval tests' routes, with both admin APIs, and acts' confirmation."""

from fastapi import APIRouter

from domainkit.contrib.auth.actions import router as actions_router
from domainkit.contrib.auth.admin import router as auth_admin_router
from domainkit.contrib.ciba.admin import router as ciba_admin_router
from domainkit_tests.sample_ciba_routes import router as ciba_routes

router = APIRouter()
router.include_router(ciba_routes)
router.include_router(actions_router, prefix="/auth")
router.include_router(auth_admin_router, prefix="/admin/auth")
router.include_router(ciba_admin_router, prefix="/admin/ciba")
