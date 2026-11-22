"""Chat pages and the small JSON API used by static/js/chat.js."""

from flask import Blueprint, abort, jsonify, render_template, request
from flask_login import current_user, login_required

from app.exceptions import BusinessRuleError
from app.models import Message
from app.services import chat_service, links, notification_service, review_service, safety_service
from app.services.chat_service import ChatNotFound

bp = Blueprint("chat", __name__)


def message_json(message: Message) -> dict:
    return {
        "id": message.id,
        "body": message.body,
        "sender_name": message.sender.name,
        "created_at": message.created_at.isoformat(timespec="seconds"),
        "mine": message.sender_id == current_user.id,
    }


@bp.route("/chats")
@login_required
def index():
    return render_template(
        "chat/list.html",
        chats=chat_service.list_my_chats(current_user),
        # The user's own unread "new message" notifications, as chat links (one query). Matched exactly.
        unread_links=notification_service.unread_links(current_user, "new_message"),
    )


@bp.route("/requests/<int:request_id>/chat")
@login_required
def detail(request_id: int):
    try:
        ride_request = chat_service.get_chat(request_id, current_user)
        messages = chat_service.list_messages(request_id, current_user)
    except ChatNotFound:
        abort(404)
    # The page (never the polling endpoint) marks this user's unread "new message" notifications for THIS chat read.
    notification_service.mark_read_for_link(current_user, "new_message", links.chat(ride_request.id))
    other = chat_service.other_participant(ride_request, current_user)
    return render_template(
        "chat/detail.html",
        ride_request=ride_request,
        ride=ride_request.ride,
        other=other,
        other_rating=review_service.get_rating_summary(other),
        can_report=safety_service.can_report(current_user, other),  # the existing rule, for the More menu
        messages=messages,
        is_active=chat_service.is_chat_active(ride_request),
        max_length=chat_service.MESSAGE_MAX_LENGTH,
    )


@bp.route("/requests/<int:request_id>/chat/messages", methods=["POST"])
@login_required
def send(request_id: int):
    data = request.get_json(silent=True) or request.form
    try:
        message = chat_service.send_message(request_id, current_user, data.get("body", ""))
    except ChatNotFound:
        abort(404)
    except BusinessRuleError as error:
        return jsonify(error=error.message), 400
    return jsonify(message_json(message)), 201


@bp.route("/requests/<int:request_id>/chat/messages")
@login_required
def poll(request_id: int):
    try:
        ride_request = chat_service.get_chat(request_id, current_user)
        messages = chat_service.list_messages(request_id, current_user, after_id=request.args.get("after", type=int))
    except ChatNotFound:
        abort(404)
    response = jsonify([message_json(m) for m in messages])
    # Lets the page stop polling and hide the send box if the chat closes while it is open.
    response.headers["X-Chat-Active"] = "true" if chat_service.is_chat_active(ride_request) else "false"
    return response
