from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiResponse
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.messaging.rest_api.v1.serializers import (
    ConversationCreateSerializer,
    ConversationListSerializer,
    ConversationMoveContainerSerializer,
    PeopleSearchResultSerializer,
    UserMessageBlockCreateSerializer,
    UserMessageBlockSerializer,
)
from apps.messaging.selectors import (
    get_conversation_by_id,
    get_conversation_block_context,
    get_unread_conversations_count,
    list_conversations_for_entity,
    list_message_blocked_users,
    search_people_to_message,
)
from apps.messaging.services import (
    accept_message_request,
    block_user_on_messages,
    initiate_conversation,
    is_pin_session_active,
    move_conversation_to_container,
    unblock_user_on_messages,
)
from apps.messaging.rest_api.v1.views.base_views import resolve_gym_context
from common.enums import ConversationContainerEnum, ConversationTypeEnum
from common.exceptions import DomainValidationError


class ConversationListCreateView(APIView):
    """
    Lists existing conversations (filtered by container: inbox, archived, spam, requests, or all)
    or initiates a new encrypted conversation channel.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Messaging"],
        summary="List Conversations",
        description="Lists conversations for the authenticated user or active gym context, optionally filtered by container.",
        parameters=[
            OpenApiParameter(name="gym_id", description="Optional Gym context UUID", required=False, type=str),
            OpenApiParameter(name="container", description="Filter container: 'inbox' (default), 'archived', 'spam', 'requests', or 'all'", required=False, type=str),
            OpenApiParameter(name="limit", description="Optional pagination limit (1-100)", required=False, type=int),
        ],
        responses={200: ConversationListSerializer(many=True)},
    )
    def get(self, request):
        gym = resolve_gym_context(request)
        container = request.query_params.get("container", ConversationContainerEnum.INBOX)
        limit_param = request.query_params.get("limit")
        limit = None
        if limit_param is not None:
            try:
                parsed = int(limit_param)
                if parsed > 0:
                    limit = min(parsed, 100)
            except (ValueError, TypeError):
                limit = None

        conversations = list(
            list_conversations_for_entity(
                request.user,
                gym=gym,
                limit=limit,
                container=container,
            )
        )
        pin_session_active = True if gym else is_pin_session_active(request.user, request=request)
        block_ctx = get_conversation_block_context(request.user, conversations, gym=gym)

        serializer = ConversationListSerializer(
            conversations,
            many=True,
            context={
                "request": request,
                "gym": gym,
                "pin_session_active": pin_session_active,
                **block_ctx,
            },
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Messaging"],
        summary="Create / Get Conversation",
        description="Initiates or retrieves an encrypted conversation across supported channel types.",
        request=ConversationCreateSerializer,
        responses={201: ConversationListSerializer},
    )
    def post(self, request):
        serializer = ConversationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        gym = resolve_gym_context(request)
        conversation = initiate_conversation(
            initiator_user=request.user,
            validated_data=serializer.validated_data,
            gym_context=gym,
        )
        pin_session_active = True if gym else is_pin_session_active(request.user, request=request)
        block_ctx = get_conversation_block_context(request.user, [conversation], gym=gym)

        out_serializer = ConversationListSerializer(
            conversation,
            context={
                "request": request,
                "gym": gym,
                "pin_session_active": pin_session_active,
                **block_ctx,
            },
        )
        return Response(out_serializer.data, status=status.HTTP_201_CREATED)


class ConversationDetailView(APIView):
    """
    Retrieves full details for a conversation.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Messaging"],
        summary="Get Conversation Detail",
        parameters=[
            OpenApiParameter(name="conversation_id", description="UUID of the conversation", required=True, type=str, location=OpenApiParameter.PATH),
            OpenApiParameter(name="gym_id", description="Optional Gym context UUID", required=False, type=str),
        ],
        responses={200: ConversationListSerializer},
    )
    def get(self, request, conversation_id):
        gym = resolve_gym_context(request)
        conv = get_conversation_by_id(str(conversation_id), request.user, gym=gym, prefetch_participants=True)
        pin_session_active = True if gym else is_pin_session_active(request.user, request=request)
        block_ctx = get_conversation_block_context(request.user, [conv], gym=gym)

        serializer = ConversationListSerializer(
            conv,
            context={
                "request": request,
                "gym": gym,
                "pin_session_active": pin_session_active,
                **block_ctx,
            },
        )
        return Response(serializer.data, status=status.HTTP_200_OK)


class ConversationMoveContainerView(APIView):
    """
    Transfers a conversation between storage containers ('inbox', 'archived', 'spam').
    Cannot manually transfer a conversation into 'requests'.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Messaging"],
        summary="Move Conversation to Container (Inbox / Archived / Spam)",
        request=ConversationMoveContainerSerializer,
        responses={200: OpenApiResponse(description="Conversation moved to target container.")},
    )
    def post(self, request, conversation_id):
        serializer = ConversationMoveContainerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        gym = resolve_gym_context(request)
        conv = get_conversation_by_id(str(conversation_id), request.user, gym=gym, prefetch_participants=False)
        participant = move_conversation_to_container(
            conversation=conv,
            user=request.user,
            container=serializer.validated_data["container"],
            gym=gym,
        )
        return Response(
            {
                "message": f"Conversation moved to {participant.container}.",
                "conversation_id": str(conv.id),
                "container": participant.container,
                "is_archived": participant.is_archived,
            },
            status=status.HTTP_200_OK,
        )

    def patch(self, request, conversation_id):
        return self.post(request, conversation_id)


class ConversationAcceptRequestView(APIView):
    """
    Accepts a conversation in the 'requests' container and moves it to 'inbox'.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Messaging"],
        summary="Accept Message Request",
        responses={200: OpenApiResponse(description="Message request accepted and moved to inbox.")},
    )
    def post(self, request, conversation_id):
        gym = resolve_gym_context(request)
        conv = get_conversation_by_id(str(conversation_id), request.user, gym=gym, prefetch_participants=False)
        participant = accept_message_request(
            conversation=conv,
            user=request.user,
            gym=gym,
        )
        return Response(
            {
                "message": "Message request accepted.",
                "conversation_id": str(conv.id),
                "container": participant.container,
            },
            status=status.HTTP_200_OK,
        )


class UnreadConversationsCountView(APIView):
    """
    Returns total count of Inbox conversations with unread messages
    (used for browser tab title e.g. 'Manygym (1)' and Message menu icon badge).
    Excludes Archived, Spam, Requests, and locked E2EE conversations.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Messaging"],
        summary="Get Unread Conversations Count (Browser Tab / Menu Badge)",
        parameters=[
            OpenApiParameter(name="gym_id", description="Optional Gym context UUID", required=False, type=str),
        ],
        responses={200: OpenApiResponse(description="Unread conversation count retrieved.")},
    )
    def get(self, request):
        gym = resolve_gym_context(request)
        pin_session_active = True if gym else is_pin_session_active(request.user, request=request)
        data = get_unread_conversations_count(
            user=request.user,
            gym=gym,
            pin_session_active=pin_session_active,
        )
        return Response(data, status=status.HTTP_200_OK)


class UserMessageBlockListCreateView(APIView):
    """
    Lists or adds message-only blocks ('Block on getting messages').
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Messaging"],
        summary="List Users Blocked on Getting Messages",
        responses={200: UserMessageBlockSerializer(many=True)},
    )
    def get(self, request):
        blocks = list_message_blocked_users(request.user)
        return Response(UserMessageBlockSerializer(blocks, many=True).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Messaging"],
        summary="Block User on Getting Messages",
        request=UserMessageBlockCreateSerializer,
        responses={201: UserMessageBlockSerializer},
    )
    def post(self, request):
        serializer = UserMessageBlockCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        block_obj = block_user_on_messages(
            blocker=request.user,
            target_user_id=str(serializer.validated_data["user_id"]),
        )
        return Response(UserMessageBlockSerializer(block_obj).data, status=status.HTTP_201_CREATED)


class UserMessageBlockDetailView(APIView):
    """
    Removes a message-only block ('Block on getting messages').
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Messaging"],
        summary="Unblock User on Getting Messages",
        responses={200: OpenApiResponse(description="User unblocked from getting messages.")},
    )
    def delete(self, request, user_id):
        unblock_user_on_messages(blocker=request.user, target_user_id=str(user_id))
        return Response({"message": "User unblocked on getting messages."}, status=status.HTTP_200_OK)


class ConversationBlockMessagesView(APIView):
    """
    Convenience endpoint on a User-to-User conversation to toggle 'Block on getting messages'
    against the other participant.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Messaging"],
        summary="Block Messages from Conversation Peer",
        responses={200: OpenApiResponse(description="Peer blocked on getting messages.")},
    )
    def post(self, request, conversation_id):
        conv = get_conversation_by_id(str(conversation_id), request.user, prefetch_participants=False)
        if conv.conversation_type != ConversationTypeEnum.USER_TO_USER:
            raise DomainValidationError("Message-only blocking is only supported for User-to-User conversations.")
        other_id = conv.user_b_id if conv.user_a_id == request.user.id else conv.user_a_id
        block_user_on_messages(blocker=request.user, target_user_id=str(other_id))
        return Response(
            {
                "message": "Blocked incoming messages from this user.",
                "blocked_user_id": str(other_id),
                "is_message_blocked_by_me": True,
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Messaging"],
        summary="Unblock Messages from Conversation Peer",
        responses={200: OpenApiResponse(description="Peer unblocked on getting messages.")},
    )
    def delete(self, request, conversation_id):
        conv = get_conversation_by_id(str(conversation_id), request.user, prefetch_participants=False)
        if conv.conversation_type != ConversationTypeEnum.USER_TO_USER:
            raise DomainValidationError("Message-only blocking is only supported for User-to-User conversations.")
        other_id = conv.user_b_id if conv.user_a_id == request.user.id else conv.user_a_id
        unblock_user_on_messages(blocker=request.user, target_user_id=str(other_id))
        return Response(
            {
                "message": "Unblocked incoming messages from this user.",
                "blocked_user_id": str(other_id),
                "is_message_blocked_by_me": False,
            },
            status=status.HTTP_200_OK,
        )


class FindPeopleToMessageView(APIView):
    """
    Searches people to message strictly from the authenticated user's Follows + Followers.
    Designed to power the inbox 'Find people to message' modal/offcanvas without a dedicated page.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Messaging"],
        summary="Find People to Message (Follows + Followers Only)",
        description=(
            "Searches users strictly within the authenticated user's Follows and Followers lists "
            "for starting or jumping into a direct conversation from an offcanvas/modal."
        ),
        parameters=[
            OpenApiParameter(name="q", description="Search query matching name or email.", required=False, type=str),
            OpenApiParameter(name="limit", description="Max results to return (default 20, max 50).", required=False, type=int),
        ],
        responses={200: PeopleSearchResultSerializer(many=True)},
    )
    def get(self, request):
        query = request.query_params.get("q")
        if query is None:
            query = request.query_params.get("search")

        limit_param = request.query_params.get("limit")
        limit = 20
        if limit_param is not None:
            try:
                parsed = int(limit_param)
                if parsed > 0:
                    limit = min(parsed, 50)
            except (ValueError, TypeError):
                limit = 20

        people = search_people_to_message(request.user, query=query, limit=limit)
        serializer = PeopleSearchResultSerializer(people, many=True)
        return Response(
            {
                "count": len(serializer.data),
                "results": serializer.data,
            },
            status=status.HTTP_200_OK,
        )
