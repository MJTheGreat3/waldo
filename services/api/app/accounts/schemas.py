"""Request and response bodies for the accounts endpoints."""

import uuid
from typing import Annotated

from pydantic import BaseModel, EmailStr, Field, StringConstraints

# NIST SP 800-63B: at least 8 characters, allow long passphrases, no
# composition rules. 10 is our minimum; 128 caps hashing cost.
Password = Annotated[str, Field(min_length=10, max_length=128)]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class RegisterIn(BaseModel):
    email: EmailStr
    password: Password
    display_name: DisplayName


class LoginIn(BaseModel):
    email: EmailStr
    # No length rule here: a wrong length is just a wrong password.
    password: Annotated[str, Field(max_length=128)]


class ProfileIn(BaseModel):
    display_name: DisplayName


# The current password is checked, not validated: a wrong length is just wrong.
CurrentPassword = Annotated[str, Field(max_length=128)]


class PasswordIn(BaseModel):
    current_password: CurrentPassword
    new_password: Password


class DeleteAccountIn(BaseModel):
    password: CurrentPassword


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: str


class SessionOut(BaseModel):
    user: UserOut
    csrf_token: str
