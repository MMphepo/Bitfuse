import uuid
from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone_number = models.CharField(max_length=20, unique=True, null=True, blank=True, default=None)
    national_id_number = models.CharField(max_length=50, blank=True, null=True)
    location = models.CharField(max_length=100, blank=True)
    profile_picture = models.URLField(blank=True, null=True)

    email_verified = models.BooleanField(default=False)
    first_login_email_verified = models.BooleanField(default=False)
    phone_verified = models.BooleanField(default=False)
    phone_verified_at = models.DateTimeField(null=True, blank=True)

    VERIFICATION_CHOICES = [
        ("unverified", "Unverified"),
        ("pending", "Pending KYC Review"),
        ("verified", "Verified"),
        ("rejected", "Rejected"),
    ]
    verification_status = models.CharField(
        max_length=20, choices=VERIFICATION_CHOICES, default="unverified"
    )

    blnk_wallet_balance_id = models.CharField(max_length=100, blank=True, null=True)
    blnk_ledger_id = models.CharField(max_length=100, blank=True, null=True)

    google_id = models.CharField(max_length=255, blank=True, null=True, unique=True)

    @property
    def is_trading_eligible(self):
        return (
            self.is_active
            and self.email_verified
            and self.phone_verified
            and self.verification_status == "verified"
        )

    def __str__(self):
        return self.username


class Wallet(models.Model):
    CURRENCY_CHOICES = [("MWK", "MWK"), ("USDT", "USDT")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="wallets")
    currency = models.CharField(max_length=10, choices=CURRENCY_CHOICES)
    blnk_balance_id = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "currency")

    def __str__(self):
        return f"{self.user.username} — {self.currency}"


class Transaction(models.Model):
    TX_TYPE_CHOICES = [
        ("Buy", "Buy"),
        ("Sell", "Sell"),
    ]
    TX_STATUS_CHOICES = [
        ("Completed", "Completed"),
        ("Pending", "Pending"),
        ("Cancelled", "Cancelled"),
        ("Disputed", "Disputed"),
    ]
    METHOD_CHOICES = [
        ("Airtel Money", "Airtel Money"),
        ("TNM Mpamba", "TNM Mpamba"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="transactions")
    type = models.CharField(max_length=10, choices=TX_TYPE_CHOICES)
    amount_usdt = models.DecimalField(max_digits=18, decimal_places=6)
    amount_mwk = models.DecimalField(max_digits=18, decimal_places=2)
    rate = models.DecimalField(max_digits=10, decimal_places=2)
    fee = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=TX_STATUS_CHOICES, default="Pending")
    method = models.CharField(max_length=20, choices=METHOD_CHOICES)
    phone = models.CharField(max_length=20)
    reference = models.CharField(max_length=50, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.type} {self.amount_usdt} USDT — {self.reference}"


class Notification(models.Model):
    """In-app notification shown to a user as their order moves through the flow."""

    LEVEL_CHOICES = [
        ("info", "Info"),
        ("pending", "Pending"),
        ("success", "Success"),
        ("error", "Error"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES, default="info")
    title = models.CharField(max_length=120)
    body = models.TextField(blank=True, default="")
    reference = models.CharField(max_length=50, blank=True, default="")
    read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username}: {self.title}"


class PlatformAccount(models.Model):
    """Singleton-style row holding the platform's own Blnk balance IDs."""
    ledger_id = models.CharField(max_length=100)
    mwk_float_balance_id = models.CharField(max_length=100)
    usdt_float_balance_id = models.CharField(max_length=100)
    mwk_external_contra_id = models.CharField(max_length=100)
    usdt_external_contra_id = models.CharField(max_length=100)  # represents USDT in/out via the blockchain
    usdt_frozen_balance_id = models.CharField(max_length=100, blank=True, default="")  # escrow for locked sell USDT

    class Meta:
        verbose_name = "Platform Account"
        verbose_name_plural = "Platform Account"

    def __str__(self):
        return f"Platform Account (ledger: {self.ledger_id})"


class Rate(models.Model):
    buy_rate = models.DecimalField(max_digits=10, decimal_places=2, help_text="MWK charged per 1 USDT bought")
    sell_rate = models.DecimalField(max_digits=10, decimal_places=2, help_text="MWK paid per 1 USDT sold")
    buy_fee_percent = models.DecimalField(max_digits=5, decimal_places=2, default=1.0)
    sell_fee_percent = models.DecimalField(max_digits=5, decimal_places=2, default=1.0)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def current(cls):
        """Return the latest rate, or a safe default (buy 4900 / sell 4050, fee 1%) if none exist."""
        try:
            return cls.objects.latest("updated_at")
        except cls.DoesNotExist:
            return cls(
                buy_rate=Decimal("4900.00"),
                sell_rate=Decimal("4550.00"),
                buy_fee_percent=Decimal("1.00"),
                sell_fee_percent=Decimal("1.00"),
            )

    def __str__(self):
        return f"Buy: {self.buy_rate} / Sell: {self.sell_rate}"


class Transfer(models.Model):
    STATUS_CHOICES = [
        ("Pending", "Pending"),
        ("Completed", "Completed"),
        ("Failed", "Failed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference = models.CharField(max_length=50, unique=True)
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sent_transfers")
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name="received_transfers")
    amount = models.DecimalField(max_digits=18, decimal_places=6)
    currency = models.CharField(max_length=10, default="USDT")
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="Pending")
    idempotency_key = models.CharField(max_length=100, unique=True)
    blnk_tx_id = models.CharField(max_length=100, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Transfer {self.reference}: {self.sender.username} -> {self.recipient.username} ({self.amount} {self.currency})"


class EmailVerificationToken(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="email_tokens")
    token_hash = models.CharField(max_length=128, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Email token for {self.user.email} (used={self.used})"


class PasswordResetToken(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="password_tokens")
    token_hash = models.CharField(max_length=128, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Password token for {self.user.email} (used={self.used})"


class PhoneOTP(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("verified", "Verified"),
        ("expired", "Expired"),
        ("failed", "Failed"),
        ("superseded", "Superseded"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="phone_otps", null=True, blank=True)
    phone_number = models.CharField(max_length=30, db_index=True)
    otp_hash = models.CharField(max_length=128)
    attempts = models.IntegerField(default=0)
    send_count = models.IntegerField(default=1)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    provider_batch_id = models.CharField(max_length=100, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    last_sent_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)
    used = models.BooleanField(default=False)
    purpose = models.CharField(max_length=30, default="phone_verification")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"OTP for {self.phone_number} (status={self.status})"


class EmailOTPChallenge(models.Model):
    PURPOSE_FIRST_LOGIN = "first_login"
    PURPOSE_PASSWORD_RESET = "password_reset"
    PURPOSE_CHOICES = [
        (PURPOSE_FIRST_LOGIN, "First login"),
        (PURPOSE_PASSWORD_RESET, "Password reset"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="email_otp_challenges")
    purpose = models.CharField(max_length=30, choices=PURPOSE_CHOICES)
    otp_hash = models.CharField(max_length=128)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    last_sent_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "purpose"],
                condition=models.Q(used=False),
                name="emailotp_active_u_p_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "purpose", "created_at"]),
        ]

    def __str__(self):
        return f"Email OTP challenge {self.pk} ({self.purpose})"


class UserSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    session_key = models.UUIDField(default=uuid.uuid4, unique=True, db_index=True)
    current_jti = models.CharField(max_length=255, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_activity = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True, db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Session {self.session_key} for {self.user.username} (active={self.is_active})"
