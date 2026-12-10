from dataclasses import asdict, dataclass
from datetime import datetime

from marshmallow import Schema, ValidationError, fields, validate, validates_schema


# --- Data Transfer Objects (DTO) ---
@dataclass
class UserDTO:
    id: int
    name: str
    role: str


@dataclass
class CategoryDTO:
    id: int
    name: str
    user_id: int | None


@dataclass
class RecordDTO:
    id: int
    user_id: int
    category_id: int
    amount: float
    created_at: datetime


class UserDTOSchema(Schema):
    id = fields.Int(required=True)
    name = fields.Str(required=True)
    role = fields.Str(required=True)


class CategoryDTOSchema(Schema):
    id = fields.Int(required=True)
    name = fields.Str(required=True)
    user_id = fields.Int(allow_none=True, required=True)


class RecordDTOSchema(Schema):
    id = fields.Int(required=True)
    user_id = fields.Int(required=True)
    category_id = fields.Int(required=True)
    amount = fields.Float(required=True)
    created_at = fields.DateTime(format="iso", required=True)


# --- Схеми валідації вхідних даних ---
class RegisterSchema(Schema):
    name = fields.Str(required=True, validate=validate.Length(min=1, max=100))
    password = fields.Str(required=True, validate=validate.Length(min=6, max=128))


class LoginSchema(Schema):
    name = fields.Str(required=True, validate=validate.Length(min=1, max=100))
    password = fields.Str(required=True, validate=validate.Length(min=1, max=128))


class UserRoleUpdateSchema(Schema):
    role = fields.Str(
        required=True,
        validate=validate.OneOf(["user", "auditor", "admin"]),
    )


class CategoryCreateSchema(Schema):
    name = fields.Str(required=True, validate=validate.Length(min=1, max=100))
    user_id = fields.Int(
        required=False,
        allow_none=True,
        load_default=None,
        validate=validate.Range(min=1),
    )


class CategoryQuerySchema(Schema):
    user_id = fields.Int(required=False, validate=validate.Range(min=1))


class RecordCreateSchema(Schema):
    user_id = fields.Int(required=False, validate=validate.Range(min=1))
    category_id = fields.Int(required=True, validate=validate.Range(min=1))
    amount = fields.Float(required=True, validate=validate.Range(min=0.01))
    created_at = fields.DateTime(format="iso", required=False, load_default=None)


class RecordQuerySchema(Schema):
    user_id = fields.Int(required=False, validate=validate.Range(min=1))
    category_id = fields.Int(required=False, validate=validate.Range(min=1))

    @validates_schema
    def validate_at_least_one_param(self, data, **kwargs):
        if "user_id" not in data and "category_id" not in data:
            raise ValidationError(
                "At least one query parameter ('user_id' or 'category_id') "
                "is required for filtration"
            )


def serialize_user(user) -> dict:
    dto = UserDTO(id=user.id, name=user.name, role=user.role)
    return UserDTOSchema().dump(asdict(dto))


def serialize_category(category) -> dict:
    dto = CategoryDTO(
        id=category.id,
        name=category.name,
        user_id=category.user_id,
    )
    return CategoryDTOSchema().dump(asdict(dto))


def serialize_record(record) -> dict:
    dto = RecordDTO(
        id=record.id,
        user_id=record.user_id,
        category_id=record.category_id,
        amount=record.amount,
        created_at=record.created_at,
    )
    return RecordDTOSchema().dump(asdict(dto))
