#!/usr/bin/env bash

set -e

BASE_DIR="backend"

echo "Creating backend structure..."

# Create main directories
mkdir -p "$BASE_DIR"/_shared/shared
mkdir -p "$BASE_DIR"/{individuals,teams,achievements,auth,metadata}

# Create __init__.py in all Python dirs
find "$BASE_DIR" -type d -exec touch {}/__init__.py \;

# ---------- Shared Layer ----------
cat <<EOF > "$BASE_DIR/_shared/shared/config.py"
import os

PG_CONFIG = {
    "host": os.getenv("PG_HOST"),
    "port": os.getenv("PG_PORT", "5432"),
    "user": os.getenv("PG_USER"),
    "password": os.getenv("PG_PASSWORD"),
    "database": os.getenv("PG_DATABASE"),
}

IS_LOCAL = os.getenv("IS_LOCAL", "false").lower() == "true"
EOF

cat <<EOF > "$BASE_DIR/_shared/shared/app_factory.py"
from fastapi import FastAPI

def create_app() -> FastAPI:
    app = FastAPI()
    return app

def create_handler(app: FastAPI):
    from mangum import Mangum
    return Mangum(app)
EOF

cat <<EOF > "$BASE_DIR/_shared/shared/serializers.py"
from datetime import datetime
from decimal import Decimal

def _serialize(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value
EOF

cat <<EOF > "$BASE_DIR/_shared/shared/auth.py"
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer

security = HTTPBearer()

def get_current_user(credentials=Depends(security)):
    token = credentials.credentials
    # TODO: decode & verify JWT
    if not token:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return {"user_id": "mock"}
EOF

cat <<EOF > "$BASE_DIR/_shared/shared/exceptions.py"
from fastapi import HTTPException

class AppException(HTTPException):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(status_code=status_code, detail={
            "code": code,
            "message": message
        })
EOF

# postgres_service assumed already exists
touch "$BASE_DIR/_shared/shared/postgres_service.py"

# ---------- Feature Modules Template ----------
create_module () {
    MODULE=$1

    mkdir -p "$BASE_DIR/$MODULE"

    cat <<EOF > "$BASE_DIR/$MODULE/main.py"
from fastapi import APIRouter
from _shared.shared.app_factory import create_app, create_handler

app = create_app()
router = APIRouter(prefix="/api/$MODULE")

@router.get("/")
def get_all():
    return {"message": "GET $MODULE"}

@router.post("/")
def create():
    return {"message": "POST $MODULE"}

@router.put("/{id}")
def update(id: str):
    return {"message": f"PUT $MODULE {id}"}

@router.delete("/{id}")
def delete(id: str):
    return {"message": f"DELETE $MODULE {id}"}

app.include_router(router)

handler = create_handler(app)
EOF
}

# Create CRUD modules
create_module "individuals"
create_module "teams"
create_module "achievements"

# ---------- Auth Module ----------
cat <<EOF > "$BASE_DIR/auth/main.py"
from fastapi import APIRouter
from _shared.shared.app_factory import create_app, create_handler

app = create_app()
router = APIRouter(prefix="/api/auth")

@router.post("/login")
def login():
    return {"message": "login"}

@router.post("/register")
def register():
    return {"message": "register"}

@router.post("/refresh")
def refresh():
    return {"message": "refresh"}

app.include_router(router)

handler = create_handler(app)
EOF

# ---------- Metadata Module ----------
cat <<EOF > "$BASE_DIR/metadata/main.py"
from fastapi import APIRouter
from _shared.shared.app_factory import create_app, create_handler

app = create_app()
router = APIRouter(prefix="/api/metadata")

@router.get("/")
def get_metadata():
    return {"message": "metadata"}

app.include_router(router)

handler = create_handler(app)
EOF

echo "Structure created successfully."