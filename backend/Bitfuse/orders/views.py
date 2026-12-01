import logging

from rest_framework import generics, permissions, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView
from accounts.recaptcha import get_client_ip, verify_recaptcha
from accounts.services import BlnkReferenceError
from Bitfuse.throttling import ConfigurableScopedRateThrottle

from accounts.email_notifications import notify_admin, user_display_name
from accounts.models import Rate
from .models import Order
from .payment_methods import payment_methods
from .permissions import IsPaymentVerifier
from .serializers import (
    AdminOrderReviewSerializer,
    CreateBuyOrderSerializer,
    CreateSellOrderSerializer,
    OrderSerializer,
    RejectPaymentSerializer,
    SubmitPaymentSerializer,
    VerifyPaymentSerializer,
)
from .services import (
    OrderError,
    complete_buy_order,
    complete_sell_order,
    expire_order_if_due,
    reject_payment,
    start_review,
    submit_payment,
    verify_payment,
)

logger = logging.getLogger(__name__)


def _require_verified_kyc(user):
    """Trading gate: requires active account, verified email, verified phone, and verified KYC."""
    if not user or not user.is_authenticated:
        raise PermissionDenied("Authentication required.")
    if not user.is_active:
        raise PermissionDenied("Account is inactive.")
    if not user.email_verified:
        raise PermissionDenied("Please verify your email address to enable trading.")
    if not user.phone_verified:
        raise PermissionDenied("Please complete phone verification to enable trading.")
    if user.verification_status != "verified":
        if user.verification_status == "pending":
            raise PermissionDenied("Your KYC verification is currently pending review.")
        elif user.verification_status == "rejected":
            raise PermissionDenied("Your KYC verification was rejected. Please resubmit identity verification.")
        else:
            raise PermissionDenied("Complete KYC identity verification to enable trading.")


def _error(exc):
    return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


def _notify_order_created(order):
    notify_admin(
        f"New {order.order_type} trade order",
        f"A {order.order_type} trade order was created. "
        f"User ID: {order.user_id}. Reference: {order.reference_number}. "
        f"Amount: {order.usdt_amount} USDT. Status: {order.status}.",
        initiator=user_display_name(order.user),
    )


class CreateBuyOrderView(generics.CreateAPIView):
    serializer_class = CreateBuyOrderSerializer
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ConfigurableScopedRateThrottle]
    throttle_scope = "financial"

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = serializer.save()
        _notify_order_created(order)
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)

    def post(self, request, *args, **kwargs):
        recaptcha_token = request.data.get("recaptcha_token")
        verify_recaptcha(
            recaptcha_token,
            expected_action="buy",
            is_financial=True,
            request_ip=get_client_ip(request),
        )
        _require_verified_kyc(request.user)
        return super().post(request, *args, **kwargs)


class CreateSellOrderView(generics.CreateAPIView):
    serializer_class = CreateSellOrderSerializer
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ConfigurableScopedRateThrottle]
    throttle_scope = "financial"

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = serializer.save()
        _notify_order_created(order)
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)

    def post(self, request, *args, **kwargs):
        recaptcha_token = request.data.get("recaptcha_token")
        verify_recaptcha(
            recaptcha_token,
            expected_action="sell",
            is_financial=True,
            request_ip=get_client_ip(request),
        )
        _require_verified_kyc(request.user)
        return super().post(request, *args, **kwargs)


class BuyInformationView(APIView):
    """GET /api/v1/orders/buy-information/
    Returns current buy/sell rates, fee, payment methods, and limits.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        rate = Rate.current()
        methods = payment_methods()
        return Response({
            "buy_rate": str(rate.buy_rate),
            "sell_rate": str(rate.sell_rate),
            "buy_fee_percent": str(rate.buy_fee_percent),
            "sell_fee_percent": str(rate.sell_fee_percent),
            "available_payment_methods": list(methods),
            "payment_methods": list(methods.values()),
            "minimum": "10",
            "maximum": "5000",
        })


class OrderListView(generics.ListAPIView):
    serializer_class = OrderSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Order.objects.filter(user=self.request.user).order_by("-created_at")


class OrderDetailView(APIView):
    """The buyer's payment screen: amounts, merchant details, and time remaining."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, order_id):
        order = get_object_or_404(Order, id=order_id, user=request.user)
        expire_order_if_due(order)
        if order.status == Order.SETTLING:
            try:
                if order.order_type == "buy":
                    complete_buy_order(order)
                else:
                    complete_sell_order(order)
            except Exception:
                logger.exception("Could not refresh Blnk settlement for order %s.", order.reference_number)
            order.refresh_from_db()
        return Response(OrderSerializer(order).data)


class SubmitPaymentView(APIView):
    """POST /api/v1/orders/{id}/payment/ — the buyer reports their mobile money transaction ID."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, order_id):
        order = get_object_or_404(Order, id=order_id, user=request.user)
        serializer = SubmitPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            order = submit_payment(order, request.user, serializer.validated_data["transaction_id"])
        except OrderError as exc:
            return _error(exc)

        return Response(OrderSerializer(order).data)


class PaymentVerificationQueueView(generics.ListAPIView):
    """Payment Verification Center: every buy order waiting on an admin decision."""

    serializer_class = AdminOrderReviewSerializer
    permission_classes = [IsPaymentVerifier]

    def get_queryset(self):
        return (
            Order.objects.filter(order_type="buy", status__in=Order.REVIEWABLE_STATUSES)
            .select_related("user")
            .order_by("payment_submitted_at")
        )


class PaymentReviewView(APIView):
    """GET the full review sheet for one order; POST claims it for review."""

    permission_classes = [IsPaymentVerifier]

    def get(self, request, order_id):
        order = get_object_or_404(Order, id=order_id)
        return Response(AdminOrderReviewSerializer(order).data)

    def post(self, request, order_id):
        order = get_object_or_404(Order, id=order_id)
        order = start_review(order, request.user)
        return Response(AdminOrderReviewSerializer(order).data)


class VerifyPaymentView(APIView):
    """Approve a mobile money payment and settle the order through Blnk."""

    permission_classes = [IsPaymentVerifier]

    def post(self, request, order_id):
        order = get_object_or_404(Order, id=order_id)
        serializer = VerifyPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            order = verify_payment(
                order,
                request.user,
                received_amount=serializer.validated_data.get("received_amount"),
                note=serializer.validated_data.get("note", ""),
            )
        except BlnkReferenceError:
            logger.exception(
                "Could not settle verified order %s because Blnk references are unavailable.",
                order.reference_number,
            )
            return Response(
                {
                    "detail": (
                        "Payment was verified, but settlement is temporarily unavailable. "
                        "Please contact support; do not submit the payment again."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except OrderError as exc:
            return _error(exc)

        return Response(AdminOrderReviewSerializer(order).data)


class RejectPaymentView(APIView):
    permission_classes = [IsPaymentVerifier]

    def post(self, request, order_id):
        order = get_object_or_404(Order, id=order_id)
        serializer = RejectPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            order = reject_payment(order, request.user, serializer.validated_data["reason"])
        except OrderError as exc:
            return _error(exc)

        return Response(AdminOrderReviewSerializer(order).data)


class OrderConfirmView(APIView):
    """Admin-only: confirm a sell payout was sent and complete the order via Blnk.

    Buy orders are settled through the payment verification endpoints, which
    require the transaction ID and an explicit confirmation.
    """
    permission_classes = [IsPaymentVerifier]

    def post(self, request, order_id):
        order = get_object_or_404(Order, id=order_id)

        if order.order_type == "buy":
            return Response(
                {"detail": "Verify the mobile money payment via /verify-payment/ instead."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if order.status not in (Order.AWAITING_DEPOSIT, Order.SETTLING):
            return Response({"detail": "Order is not awaiting confirmation."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            order = complete_sell_order(order)
        except OrderError as exc:
            return _error(exc)
        return Response(OrderSerializer(order).data)
