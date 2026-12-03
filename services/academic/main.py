from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from services.academic import service as academic_service
from services.academic.config import settings
from services.academic.database import get_db, init_db
from services.academic.schemas import (
    AcademicStudentResponse,
    EmailUpdateResponse,
    ErrorResponse,
    HealthResponse,
    StudentCreateRequest,
    StudentEmailUpdateRequest,
    StudentListResponse,
    StudentUpdateRequest,
)
from services.academic.service import AcademicDomainError


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    if get_db not in application.dependency_overrides:
        init_db()
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="Academic Service",
        version="1.0.0",
        lifespan=_lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(AcademicDomainError)
    async def _handle_domain_error(
        _request: Request,
        exc: AcademicDomainError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(
                error_code=exc.error_code,
                message=exc.message,
            ).model_dump(),
        )

    @application.get(
        "/health",
        response_model=HealthResponse,
        tags=["Health"],
    )
    def health_check(db: Session = Depends(get_db)) -> HealthResponse | JSONResponse:
        try:
            student_count = academic_service.count_students(db)
        except SQLAlchemyError:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content=HealthResponse(
                    service=settings.service_name,
                    status="DOWN",
                    database=settings.database_name,
                    student_count=0,
                ).model_dump(),
            )
        return HealthResponse(
            service=settings.service_name,
            status="UP",
            database=settings.database_name,
            student_count=student_count,
        )

    @application.get(
        "/api/v1/students",
        response_model=StudentListResponse,
        tags=["Students"],
    )
    def list_students(db: Session = Depends(get_db)) -> StudentListResponse:
        students = academic_service.list_students(db)
        items = [AcademicStudentResponse.model_validate(item) for item in students]
        return StudentListResponse(
            source="academic",
            total=len(items),
            items=items,
        )

    @application.get(
        "/api/v1/students/{student_id}",
        response_model=AcademicStudentResponse,
        responses={404: {"model": ErrorResponse}},
        tags=["Students"],
    )
    def get_student(
        student_id: str,
        db: Session = Depends(get_db),
    ) -> AcademicStudentResponse:
        student = academic_service.get_student(db, student_id)
        return AcademicStudentResponse.model_validate(student)

    @application.post(
        "/api/v1/students",
        response_model=AcademicStudentResponse,
        status_code=status.HTTP_201_CREATED,
        responses={409: {"model": ErrorResponse}},
        tags=["Students"],
    )
    def create_student(
        payload: StudentCreateRequest,
        db: Session = Depends(get_db),
    ) -> AcademicStudentResponse:
        student = academic_service.create_student(db, payload)
        return AcademicStudentResponse.model_validate(student)

    @application.put(
        "/api/v1/students/{student_id}/email",
        response_model=EmailUpdateResponse,
        responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
        tags=["Students"],
    )
    def update_student_email(
        student_id: str,
        payload: StudentEmailUpdateRequest,
        db: Session = Depends(get_db),
    ) -> EmailUpdateResponse:
        previous_email, student = academic_service.update_student_email(
            db, student_id, payload
        )
        return EmailUpdateResponse(
            message="Student email updated in Academic (Authoritative Source)",
            previous_email=previous_email,
            student=AcademicStudentResponse.model_validate(student),
        )

    @application.put(
        "/api/v1/students/{student_id}",
        response_model=AcademicStudentResponse,
        responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
        tags=["Students"],
    )
    def update_student_profile(
        student_id: str,
        payload: StudentUpdateRequest,
        db: Session = Depends(get_db),
    ) -> AcademicStudentResponse:
        student = academic_service.update_student_profile(db, student_id, payload)
        return AcademicStudentResponse.model_validate(student)

    return application


app = create_app()
