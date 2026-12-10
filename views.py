import os
from datetime import UTC, datetime

from flask import Flask, jsonify, request
from flask_jwt_extended import (
    JWTManager,
    create_access_token,
    get_jwt,
    get_jwt_identity,
    jwt_required,
)
from flask_migrate import Migrate
from marshmallow import ValidationError
from sqlalchemy import inspect, or_, text
from sqlalchemy.exc import SQLAlchemyError

from auth import hash_password, roles_required, verify_password
from models import CategoryModel, RecordModel, UserModel, db
from schemas import (
    CategoryCreateSchema,
    CategoryQuerySchema,
    LoginSchema,
    RecordCreateSchema,
    RecordQuerySchema,
    RegisterSchema,
    UserRoleUpdateSchema,
    serialize_category,
    serialize_record,
    serialize_user,
)


def _normalize_db_url(raw_url: str) -> str:
    if raw_url.startswith("postgresql://"):
        return raw_url.replace("postgresql://", "postgresql+psycopg://", 1)
    return raw_url


app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = _normalize_db_url(
    os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://postgres:postgres@localhost:5432/expense_db",
    )
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY", "key")

db.init_app(app)
migrate = Migrate(app, db)
jwt = JWTManager(app)


def ensure_default_admin() -> None:
    """Створює початкового адміністратора після застосування міграцій."""
    admin_name = os.getenv("ADMIN_USERNAME", "admin").strip()
    admin_password = os.getenv("ADMIN_PASSWORD", "admin123")
    if not admin_name or not admin_password:
        return
    try:
        if not inspect(db.engine).has_table("users"):
            return
        if UserModel.query.filter_by(name=admin_name).first() is None:
            admin = UserModel(
                name=admin_name,
                password_hash=hash_password(admin_password),
                role="admin",
            )
            db.session.add(admin)
            db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()


with app.app_context():
    ensure_default_admin()


def error_response(code: str, message, status: int):
    return jsonify({"error": code, "message": message}), status


def current_user_id() -> int:
    return int(get_jwt_identity())


def current_user_role() -> str:
    roles = get_jwt().get("roles", [])
    return roles[0] if roles else "user"


# --- Healthcheck API (Публічні) ---
@app.route("/healthz/live", methods=["GET"])
def liveness_check():
    return jsonify(
        {
            "status": "alive",
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ), 200


@app.route("/healthz/ready", methods=["GET"])
def readiness_check():
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify(
            {
                "status": "ready",
                "database": "connected",
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ), 200
    except SQLAlchemyError:
        return jsonify(
            {
                "status": "not_ready",
                "database": "disconnected",
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ), 503


# --- Auth API (Публічні) ---
@app.route("/register", methods=["POST"])
def register():
    payload = request.get_json(silent=True)
    if payload is None:
        return error_response("invalid_request", "JSON body is required", 400)
    try:
        data = RegisterSchema().load(payload)
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    clean_name = data["name"].strip()
    if not clean_name:
        return error_response("validation_error", {"name": ["Cannot be blank"]}, 400)

    if UserModel.query.filter_by(name=clean_name).first() is not None:
        return error_response("conflict", "User with this name already exists", 409)

    user = UserModel(
        name=clean_name,
        password_hash=hash_password(data["password"]),
        role="user",
    )
    db.session.add(user)
    db.session.commit()
    return jsonify(serialize_user(user)), 201


@app.route("/login", methods=["POST"])
def login():
    payload = request.get_json(silent=True)
    if payload is None:
        return error_response("invalid_request", "JSON body is required", 400)
    try:
        data = LoginSchema().load(payload)
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    user = UserModel.query.filter_by(name=data["name"].strip()).first()
    if user is None or not verify_password(data["password"], user.password_hash):
        return error_response("unauthorized", "Invalid credentials", 401)

    access_token = create_access_token(
        identity=str(user.id),
        additional_claims={"roles": [user.role]},
    )
    return jsonify(
        {
            "access_token": access_token,
            "user": serialize_user(user),
        }
    ), 200


# --- Users API (RBAC) ---
@app.route("/users", methods=["GET"])
@roles_required("auditor", "admin")
def get_users():
    users = UserModel.query.order_by(UserModel.id).all()
    return jsonify([serialize_user(u) for u in users]), 200


@app.route("/user/<int:user_id>", methods=["GET"])
@jwt_required()
def get_user(user_id: int):
    role = current_user_role()
    if role == "user" and current_user_id() != user_id:
        return error_response("not_found", f"User {user_id} not found", 404)

    user = db.session.get(UserModel, user_id)
    if user is None:
        return error_response("not_found", f"User {user_id} not found", 404)
    return jsonify(serialize_user(user)), 200


@app.route("/user/<int:user_id>/role", methods=["PATCH"])
@roles_required("admin")
def update_user_role(user_id: int):
    payload = request.get_json(silent=True)
    if payload is None:
        return error_response("invalid_request", "JSON body is required", 400)
    try:
        data = UserRoleUpdateSchema().load(payload)
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    user = db.session.get(UserModel, user_id)
    if user is None:
        return error_response("not_found", f"User {user_id} not found", 404)

    user.role = data["role"]
    db.session.commit()
    return jsonify(serialize_user(user)), 200


@app.route("/user/<int:user_id>", methods=["DELETE"])
@roles_required("admin")
def delete_user(user_id: int):
    user = db.session.get(UserModel, user_id)
    if user is None:
        return error_response("not_found", f"User {user_id} not found", 404)
    db.session.delete(user)
    db.session.commit()
    return "", 204


# --- Categories API (RBAC + Варіант 2) ---
@app.route("/category", methods=["GET"])
@jwt_required()
def get_categories():
    try:
        query_params = CategoryQuerySchema().load(request.args)
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    role = current_user_role()
    uid = current_user_id()
    requested_uid = query_params.get("user_id")

    if role == "user":
        if requested_uid is not None and requested_uid != uid:
            return error_response("not_found", f"User {requested_uid} not found", 404)
        categories = (
            CategoryModel.query.filter(
                or_(CategoryModel.user_id.is_(None), CategoryModel.user_id == uid)
            )
            .order_by(CategoryModel.id)
            .all()
        )
    elif requested_uid is not None:
        if db.session.get(UserModel, requested_uid) is None:
            return error_response("not_found", f"User {requested_uid} not found", 404)
        categories = (
            CategoryModel.query.filter(
                or_(
                    CategoryModel.user_id.is_(None),
                    CategoryModel.user_id == requested_uid,
                )
            )
            .order_by(CategoryModel.id)
            .all()
        )
    else:
        categories = CategoryModel.query.order_by(CategoryModel.id).all()

    return jsonify([serialize_category(c) for c in categories]), 200


@app.route("/category/global", methods=["POST"])
@roles_required("admin")
def create_global_category():
    payload = request.get_json(silent=True)
    if payload is None:
        return error_response("invalid_request", "JSON body is required", 400)
    try:
        data = CategoryCreateSchema().load(payload)
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    category = CategoryModel(name=data["name"].strip(), user_id=None)
    db.session.add(category)
    db.session.commit()
    return jsonify(serialize_category(category)), 201


@app.route("/category", methods=["POST"])
@roles_required("user", "admin")
def create_personal_category():
    payload = request.get_json(silent=True)
    if payload is None:
        return error_response("invalid_request", "JSON body is required", 400)
    try:
        data = CategoryCreateSchema().load(payload)
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    role = current_user_role()
    uid = current_user_id()
    target_uid = data.get("user_id") if data.get("user_id") is not None else uid

    if role == "user" and target_uid != uid:
        return error_response("not_found", f"User {target_uid} not found", 404)

    if db.session.get(UserModel, target_uid) is None:
        return error_response("not_found", f"User {target_uid} not found", 404)

    category = CategoryModel(name=data["name"].strip(), user_id=target_uid)
    db.session.add(category)
    db.session.commit()
    return jsonify(serialize_category(category)), 201


@app.route("/category/<int:category_id>", methods=["DELETE"])
@roles_required("user", "admin")
def delete_category(category_id: int):
    category = db.session.get(CategoryModel, category_id)
    if category is None:
        return error_response("not_found", f"Category {category_id} not found", 404)

    role = current_user_role()
    uid = current_user_id()

    if category.user_id is None:
        if role != "admin":
            return error_response(
                "forbidden",
                "Only admin can delete global categories",
                403,
            )
    elif role == "user" and category.user_id != uid:
        return error_response("not_found", f"Category {category_id} not found", 404)

    db.session.delete(category)
    db.session.commit()
    return "", 204


# --- Records API (RBAC) ---
@app.route("/record", methods=["POST"])
@roles_required("user", "admin")
def create_record():
    payload = request.get_json(silent=True)
    if payload is None:
        return error_response("invalid_request", "JSON body is required", 400)
    try:
        data = RecordCreateSchema().load(payload)
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    role = current_user_role()
    uid = current_user_id()
    target_uid = data.get("user_id") if data.get("user_id") is not None else uid

    if role == "user" and target_uid != uid:
        return error_response("not_found", f"User {target_uid} not found", 404)

    user = db.session.get(UserModel, target_uid)
    if user is None:
        return error_response("not_found", f"User {target_uid} not found", 404)

    category = db.session.get(CategoryModel, data["category_id"])
    if category is None:
        return error_response(
            "not_found",
            f"Category {data['category_id']} not found",
            404,
        )

    if category.user_id is not None and category.user_id != user.id:
        return error_response(
            "not_found",
            f"Category {data['category_id']} not found",
            404,
        )

    record_kwargs = {
        "user_id": target_uid,
        "category_id": data["category_id"],
        "amount": round(data["amount"], 2),
    }
    if data.get("created_at") is not None:
        record_kwargs["created_at"] = data["created_at"]

    record = RecordModel(**record_kwargs)
    db.session.add(record)
    db.session.commit()
    return jsonify(serialize_record(record)), 201


@app.route("/record/<int:record_id>", methods=["GET"])
@jwt_required()
def get_record(record_id: int):
    record = db.session.get(RecordModel, record_id)
    if record is None:
        return error_response("not_found", f"Record {record_id} not found", 404)

    if current_user_role() == "user" and record.user_id != current_user_id():
        return error_response("not_found", f"Record {record_id} not found", 404)

    return jsonify(serialize_record(record)), 200


@app.route("/record/<int:record_id>", methods=["DELETE"])
@roles_required("user", "admin")
def delete_record(record_id: int):
    record = db.session.get(RecordModel, record_id)
    if record is None:
        return error_response("not_found", f"Record {record_id} not found", 404)

    if current_user_role() == "user" and record.user_id != current_user_id():
        return error_response("not_found", f"Record {record_id} not found", 404)

    db.session.delete(record)
    db.session.commit()
    return "", 204


@app.route("/record", methods=["GET"])
@jwt_required()
def get_records_filtered():
    try:
        query_params = RecordQuerySchema().load(request.args)
    except ValidationError as err:
        messages = err.messages
        if "_schema" in messages:
            return error_response("invalid_request", messages["_schema"][0], 400)
        return error_response("validation_error", messages, 400)

    role = current_user_role()
    uid = current_user_id()
    query = RecordModel.query

    if role == "user":
        if "user_id" in query_params and query_params["user_id"] != uid:
            return error_response(
                "not_found",
                f"User {query_params['user_id']} not found",
                404,
            )
        query = query.filter(RecordModel.user_id == uid)
    elif "user_id" in query_params:
        query = query.filter(RecordModel.user_id == query_params["user_id"])

    if "category_id" in query_params:
        query = query.filter(RecordModel.category_id == query_params["category_id"])

    records = query.order_by(RecordModel.id).all()
    return jsonify([serialize_record(r) for r in records]), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
