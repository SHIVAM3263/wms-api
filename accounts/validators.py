from django.core.exceptions import ValidationError


class MaximumLengthNoWhitespaceValidator:
    """Passwords are 12-128 characters (min handled by Django) and contain no whitespace."""

    max_length = 128

    def validate(self, password, user=None):
        if len(password) > self.max_length:
            raise ValidationError(
                f"Password must be at most {self.max_length} characters.", code="password_too_long"
            )
        if any(ch.isspace() for ch in password):
            raise ValidationError("Password must not contain whitespace.", code="password_whitespace")

    def get_help_text(self):
        return f"Your password must be at most {self.max_length} characters and contain no whitespace."
