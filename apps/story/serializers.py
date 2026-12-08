import json
import math

from rest_framework import serializers
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.base import ContentFile
from django.db.models import Case, Count, IntegerField, Max, Q, Value, When
from django.http import QueryDict
from django.utils import timezone
from django.utils.text import slugify
from django.utils.html import strip_tags
from django.urls import reverse
from datetime import date
from core.libs.images import get_cover_image_url
from apps.pages.models import SiteTheme
from .models import (
    HOME_SECTION_ICON_NAMES,
    BlogTopic,
    HomeSection,
    Audio,
    Audiobook,
    AudiobookSeries,
    AudiobookSeriesItem,
    AudioTranscriptCue,
    Video,
    Story,
    Genre,
    Category,
    Chapter,
    Mood,
    StoryJourney,
    StoryJourneyItem,
    StoryMood,
    Tag,
    Theme,
    Author,
    Review,
    Submission,
    EpubImportJob,
    BookFetchJob,
    PromptSettings,
    Blog,
    StoryQueue,
    StoryType,
    VideoType,
    VideoSeries,
    DailyStory,
    HeroTemplate,
    published_story_q,
    with_preferred_translation_only,
)
from . import reading_time
from .audio_processing import normalize_uploaded_audio
from .youtube import parse_youtube_id, parse_duration_seconds
from .excerpts import excerpt_at_query
from .rich_text import rich_text_has_content, sanitize_reader_html

CARD_COVER_SIZE = "480x640"
LARGE_COVER_SIZE = "900x1200"
BLOG_COVER_SIZE = "1200x630"
VIDEO_COVER_SIZE = "1280x1280"
AUDIOBOOK_COVER_SIZE = "1280x1280"


class GenreSerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField()

    def get_stories_count(self, obj):
        annotated_count = getattr(obj, "published_stories_count", None)
        if annotated_count is not None:
            return annotated_count
        return obj.stories.filter(published_story_q()).count()

    class Meta:
        model = Genre
        fields = ["id", "name", "slug", "description", "stories_count"]


class GenreDetailSerializer(GenreSerializer):
    stories = serializers.SerializerMethodField()

    def get_stories(self, obj):
        stories = with_preferred_translation_only(
            obj.stories.published().for_card_list().order_by("-site_published_date", "-id")
        )
        return StoryListSerializer(stories, many=True, context=self.context).data

    class Meta(GenreSerializer.Meta):
        fields = GenreSerializer.Meta.fields + ["stories"]


class CategorySerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField()

    def get_stories_count(self, obj):
        annotated_count = getattr(obj, "published_stories_count", None)
        if annotated_count is not None:
            return annotated_count
        return obj.stories.filter(published_story_q()).count()

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "description", "stories_count"]


class CategoryDetailSerializer(CategorySerializer):
    stories = serializers.SerializerMethodField()

    def get_stories(self, obj):
        stories = with_preferred_translation_only(
            obj.stories.published().for_card_list().order_by("-site_published_date", "-id")
        )
        return StoryListSerializer(stories, many=True, context=self.context).data

    class Meta(CategorySerializer.Meta):
        fields = CategorySerializer.Meta.fields + ["stories"]


class TagSerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField()

    def get_stories_count(self, obj):
        annotated_count = getattr(obj, "published_stories_count", None)
        if annotated_count is not None:
            return annotated_count
        return obj.stories.filter(published_story_q()).count()

    class Meta:
        model = Tag
        fields = ["id", "name", "slug", "description", "stories_count"]


class TagDetailSerializer(TagSerializer):
    stories = serializers.SerializerMethodField()

    def get_stories(self, obj):
        stories = with_preferred_translation_only(
            obj.stories.published().for_card_list().order_by("-site_published_date", "-id")
        )
        return StoryListSerializer(stories, many=True, context=self.context).data

    class Meta(TagSerializer.Meta):
        fields = TagSerializer.Meta.fields + ["stories"]


class ThemeSerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField()

    def get_stories_count(self, obj):
        annotated_count = getattr(obj, "published_stories_count", None)
        if annotated_count is not None:
            return annotated_count
        return obj.stories.filter(published_story_q()).count()

    class Meta:
        model = Theme
        fields = ["id", "name", "slug", "description", "stories_count"]


class ThemeDetailSerializer(ThemeSerializer):
    stories = serializers.SerializerMethodField()

    def get_stories(self, obj):
        stories = with_preferred_translation_only(
            obj.stories.published().for_card_list().order_by("-site_published_date", "-id")
        )
        return StoryListSerializer(stories, many=True, context=self.context).data

    class Meta(ThemeSerializer.Meta):
        fields = ThemeSerializer.Meta.fields + ["stories"]


class StoryTypeSerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField()

    def get_stories_count(self, obj):
        annotated_count = getattr(obj, "published_stories_count", None)
        if annotated_count is not None:
            return annotated_count
        return obj.stories.filter(published_story_q()).count()

    class Meta:
        model = StoryType
        fields = ["id", "name", "stories_count"]


class AuthorSerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField()
    titles_count = serializers.SerializerMethodField()
    years_label = serializers.SerializerMethodField()
    country_label = serializers.SerializerMethodField()
    formats = serializers.SerializerMethodField()

    def get_stories_count(self, obj):
        annotated_count = getattr(obj, "published_stories_count", None)
        if annotated_count is not None:
            return annotated_count
        return obj.stories.filter(published_story_q()).count()

    def get_titles_count(self, obj):
        return self.get_stories_count(obj)

    def get_years_label(self, obj):
        if (obj.years_label or "").strip():
            return obj.years_label.strip()
        birth, death = obj.birth_year, obj.death_year
        def year(value):
            return f"{abs(value)} BC" if value is not None and value < 0 else str(value) if value is not None else ""
        if birth is not None and death is not None:
            return f"{year(birth)}–{year(death)}"
        if birth is not None:
            return f"b. {year(birth)}"
        if death is not None:
            return f"d. {year(death)}"
        return ""

    def get_country_label(self, obj):
        return (obj.country_label or "").strip() or (obj.get_country_display() if obj.country else "")

    def get_formats(self, obj):
        return {
            "audio": bool(getattr(obj, "has_audio_format", False)),
            "video": bool(getattr(obj, "has_video_format", False)),
            "read_along": bool(getattr(obj, "has_read_along_format", False)),
        }

    class Meta:
        model = Author
        fields = [
            "id", "slug", "name", "sort_name", "bio", "image", "birth_year", "death_year",
            "years_label", "country", "country_label", "era", "known_for", "is_traditional",
            "titles_count", "stories_count", "formats",
        ]


class StoryUserSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    username = serializers.CharField()
    display_name = serializers.CharField(allow_null=True)


class AdminAuthorSerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField(read_only=True)

    def get_stories_count(self, obj):
        return obj.stories.count()

    class Meta:
        model = Author
        fields = [
            "id", "slug", "name", "sort_name", "bio", "image", "birth_year", "death_year",
            "years_label", "country", "country_label", "era", "known_for", "is_traditional",
            "is_house", "stories_count",
        ]
        extra_kwargs = {"slug": {"required": False}}


class AdminGenreSerializer(serializers.ModelSerializer):
    # slug is read-only here — the admin management panel's create/update
    # form is name-only (matching AdminCategorySerializer's existing
    # behavior), the viewset's perform_create generates it, and it's never
    # regenerated on rename so /genre/<slug> URLs already out there don't break.
    stories_count = serializers.SerializerMethodField(read_only=True)

    def get_stories_count(self, obj):
        return obj.stories.count()

    class Meta:
        model = Genre
        fields = ["id", "name", "slug", "stories_count"]
        read_only_fields = ["slug"]


class AdminTagSerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField(read_only=True)

    def get_stories_count(self, obj):
        return obj.stories.count()

    class Meta:
        model = Tag
        fields = ["id", "name", "slug", "stories_count"]
        read_only_fields = ["slug"]


class AdminThemeSerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField(read_only=True)

    def get_stories_count(self, obj):
        return obj.stories.count()

    class Meta:
        model = Theme
        fields = ["id", "name", "slug", "stories_count"]
        read_only_fields = ["slug"]


class AdminMoodSerializer(serializers.ModelSerializer):
    """The mood vocabulary as the admin panel edits it.

    `stories_count` counts only assignments readers can actually see, matching
    the public mood list — an admin comparing the two should not find them
    disagreeing. `pending_review_count` is the other half of that picture: how
    many machine suggestions are waiting on someone.
    """

    stories_count = serializers.SerializerMethodField(read_only=True)
    pending_review_count = serializers.SerializerMethodField(read_only=True)

    def get_stories_count(self, obj):
        return obj.story_moods.filter(
            Q(source=StoryMood.SOURCE_ADMIN) | Q(reviewed=True)
        ).count()

    def get_pending_review_count(self, obj):
        return obj.story_moods.filter(source=StoryMood.SOURCE_AI, reviewed=False).count()

    class Meta:
        model = Mood
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "icon",
            "active",
            "order",
            "stories_count",
            "pending_review_count",
        ]
        read_only_fields = ["slug"]


class AdminStoryMoodSerializer(serializers.ModelSerializer):
    """One mood assignment, with the provenance §8.5 requires kept visible."""

    mood_name = serializers.CharField(source="mood.name", read_only=True)
    mood_slug = serializers.CharField(source="mood.slug", read_only=True)
    mood_icon = serializers.CharField(source="mood.icon", read_only=True)
    story_title = serializers.CharField(source="story.title", read_only=True)
    story_slug = serializers.CharField(source="story.slug", read_only=True)
    is_public = serializers.BooleanField(read_only=True)

    class Meta:
        model = StoryMood
        fields = [
            "id",
            "story",
            "story_title",
            "story_slug",
            "mood",
            "mood_name",
            "mood_slug",
            "mood_icon",
            "source",
            "reviewed",
            "note",
            "is_public",
            "created_at",
        ]
        read_only_fields = ["created_at"]


class AdminStoryJourneyItemSerializer(serializers.ModelSerializer):
    """One story's place in a journey, with just enough of the story to show a
    row without a second request."""

    story_title = serializers.CharField(source="story.title", read_only=True)
    story_slug = serializers.CharField(source="story.slug", read_only=True)
    story_cover = serializers.SerializerMethodField(read_only=True)
    story_published = serializers.BooleanField(source="story.is_published", read_only=True)

    def get_story_cover(self, obj):
        return get_cover_image_url(
            obj.story.cover_image_file,
            obj.story.cover_image,
            self.context.get("request"),
            size=CARD_COVER_SIZE,
        )

    class Meta:
        model = StoryJourneyItem
        fields = [
            "id",
            "story",
            "story_title",
            "story_slug",
            "story_cover",
            "story_published",
            "position",
            "required",
        ]


class AdminStoryJourneySerializer(serializers.ModelSerializer):
    items = AdminStoryJourneyItemSerializer(many=True, read_only=True)
    item_count = serializers.SerializerMethodField(read_only=True)
    required_count = serializers.SerializerMethodField(read_only=True)

    def get_item_count(self, obj):
        return obj.items.count()

    def get_required_count(self, obj):
        return obj.items.filter(required=True).count()

    class Meta:
        model = StoryJourney
        fields = [
            "id",
            "title",
            "slug",
            "description",
            "cover_image",
            "type",
            "active",
            "order",
            "items",
            "item_count",
            "required_count",
            "created_at",
        ]
        read_only_fields = ["slug", "created_at"]


class AdminCategorySerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField(read_only=True)

    def get_stories_count(self, obj):
        return obj.stories.count()

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "stories_count"]
        read_only_fields = ["slug"]


class PublicVideoTypeSerializer(serializers.ModelSerializer):
    videos_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = VideoType
        fields = ["id", "name", "videos_count"]


class AdminVideoTypeSerializer(serializers.ModelSerializer):
    videos_count = serializers.SerializerMethodField(read_only=True)

    def get_videos_count(self, obj):
        return obj.videos.count()

    class Meta:
        model = VideoType
        fields = ["id", "name", "videos_count"]


class AdminStoryTypeSerializer(serializers.ModelSerializer):
    stories_count = serializers.SerializerMethodField(read_only=True)

    def get_stories_count(self, obj):
        return obj.stories.count()

    class Meta:
        model = StoryType
        fields = ["id", "name", "stories_count"]


class StoryListSerializer(serializers.ModelSerializer):
    genres = serializers.SerializerMethodField()
    categories = serializers.SerializerMethodField()
    author = serializers.SerializerMethodField()
    story_type = serializers.CharField(source="story_type.name", read_only=True)
    summary_reading_minutes = serializers.SerializerMethodField()
    quick_read_progress = serializers.SerializerMethodField()
    reviews_count = serializers.SerializerMethodField()
    is_favorite = serializers.SerializerMethodField()
    favorites_count = serializers.SerializerMethodField()
    cover_image = serializers.SerializerMethodField()
    # Declared explicitly (rather than letting ModelSerializer bind the model's
    # has_audio()/has_video() methods, which call .exists() and N+1 per row).
    has_audio = serializers.SerializerMethodField()
    has_video = serializers.SerializerMethodField()
    has_read_along = serializers.SerializerMethodField()
    audio_minutes = serializers.SerializerMethodField()
    reading_time_minutes = serializers.SerializerMethodField()
    # True/False where the queryset annotates `_has_text` (the Library list);
    # null elsewhere, meaning "not computed" rather than "no text".
    has_text = serializers.SerializerMethodField()

    def get_has_text(self, obj):
        return getattr(obj, "_has_text", None)

    @staticmethod
    def _prefetched(obj, relation):
        cache = getattr(obj, "_prefetched_objects_cache", None)
        return cache.get(relation) if cache is not None else None

    def get_genres(self, obj):
        prefetched = self._prefetched(obj, "genres")
        rows = prefetched if prefetched is not None else obj.genres.all()
        return [genre.name for genre in rows[:2]]

    def get_categories(self, obj):
        prefetched = self._prefetched(obj, "categories")
        rows = prefetched if prefetched is not None else obj.categories.all()
        return [category.name for category in rows[:2]]

    def _has_related(self, obj, relation):
        prefetched = self._prefetched(obj, relation)
        if prefetched is not None:
            return len(prefetched) > 0
        return getattr(obj, relation).exists()

    def get_has_audio(self, obj):
        return self._has_related(obj, "audios")

    def get_has_video(self, obj):
        return self._has_related(obj, "videos")

    def get_has_read_along(self, obj):
        # Off the same "audios" prefetch has_audio already uses — no extra
        # query. Mirrors AudioSerializer.get_read_along_available's own
        # per-track rule (audio_file present + transcript has real content),
        # not just StoryFilter.filter_has_read_along's cheaper DB-side
        # emptiness check, since this runs in Python against already-loaded
        # rows and can afford the exact rich-text parse.
        prefetched = self._prefetched(obj, "audios")
        rows = prefetched if prefetched is not None else obj.audios.all()
        return any(audio.audio_file and rich_text_has_content(audio.transcript) for audio in rows)

    def get_audio_minutes(self, obj):
        if hasattr(obj, "_audio_seconds"):
            total_seconds = getattr(obj, "_audio_seconds")
        else:
            prefetched = self._prefetched(obj, "audios")
            rows = prefetched if prefetched is not None else obj.audios.all()
            durations = [
                audio.duration_seconds
                for audio in rows
                if audio.audio_file
                and audio.duration_seconds is not None
                and audio.duration_seconds > 0
            ]
            total_seconds = sum(durations) if durations else None
        if not total_seconds or total_seconds <= 0:
            return None
        return math.ceil(total_seconds / 60)

    # Name only (not the full nested author object list responses use
    # elsewhere) — just enough for cards/fallback covers to credit the
    # author without bloating list payloads. Pair with select_related("author")
    # on the queryset wherever this serializer is used, or this N+1s per row.
    def get_author(self, obj):
        return obj.author.name if obj.author_id else None

    # Availability + estimate only — never the full summary body — so the
    # homepage Quick Read section (and any other list view) can show "3 min
    # read" and link to /quick-read/:slug without shipping the whole summary
    # HTML in every list response. The full text is only in StoryDetailSerializer.
    def get_summary_reading_minutes(self, obj):
        if obj.cached_summary_reading_minutes is not None:
            return obj.cached_summary_reading_minutes
        return reading_time.summary_reading_minutes(obj.summary) if obj.summary else None

    def get_quick_read_progress(self, obj):
        request = self.context.get("request")
        if not request or not request.user or not request.user.is_authenticated:
            return None
        return getattr(obj, "_quick_read_progress", None)

    # The cached counterpart of StoryDetailSerializer.reading_time_minutes, so
    # cards, search results, recommendations and Continue Reading can all show
    # the same "12 min read" the detail page shows. Reads denormalized columns
    # only — see reading_time.story_reading_minutes_cached.
    def get_reading_time_minutes(self, obj):
        return reading_time.story_reading_minutes_cached(obj)

    def get_reviews_count(self, obj):
        annotated = getattr(obj, "_reviews_count", None)
        return annotated if annotated is not None else obj.reviews.count()

    def get_is_favorite(self, obj):
        request = self.context.get("request")
        if not request or not request.user or not request.user.is_authenticated:
            return False
        annotated = getattr(obj, "_is_favorite", None)
        if annotated is not None:
            return annotated
        return obj.favorites.filter(user=request.user).exists()

    def get_favorites_count(self, obj):
        annotated = getattr(obj, "_favorites_count", None)
        return annotated if annotated is not None else obj.favorites.count()

    cover_image_size = CARD_COVER_SIZE

    def get_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.cover_image_file, obj.cover_image, request, size=self.cover_image_size)

    class Meta:
        model = Story
        fields = [
            "id",
            "title",
            "slug",
            "story_type",
            "language",
            "site_published_date",
            "cover_image",
            "rating",
            "views",
            "has_audio",
            "has_video",
            "has_read_along",
            "audio_minutes",
            "genres",
            "categories",
            "author",
            "summary_reading_minutes",
            "quick_read_progress",
            "reading_time_minutes",
            "reviews_count",
            "is_favorite",
            "favorites_count",
            "is_original",
            "country",
            "has_text",
        ]


class FeaturedStorySerializer(StoryListSerializer):
    cover_image_size = LARGE_COVER_SIZE

    class Meta(StoryListSerializer.Meta):
        fields = StoryListSerializer.Meta.fields + ["about"]


class StoryCardWithSummarySerializer(StoryListSerializer):
    """Thin StoryListSerializer subclass used only for homepage sections with
    display.show_summary enabled. Keeps `summary` off the shared StoryListSerializer."""

    summary = serializers.SerializerMethodField()

    def get_summary(self, obj):
        raw = strip_tags(obj.summary or obj.about or "").strip()
        if not raw:
            return ""
        text = " ".join(raw.split())
        if len(text) <= 160:
            return text
        trimmed = text[:160].rsplit(" ", 1)[0].rstrip(" ,;:-")
        return f"{trimmed or text[:159]}…"

    class Meta(StoryListSerializer.Meta):
        fields = StoryListSerializer.Meta.fields + ["summary"]


class DailyStorySerializer(serializers.ModelSerializer):
    """Today's pick: either a story or a video, the other is null."""

    story = FeaturedStorySerializer(read_only=True, allow_null=True)
    video = serializers.SerializerMethodField()

    def get_video(self, obj):
        if obj.video_id is None:
            return None
        return PublicVideoSerializer(obj.video, context=self.context).data

    class Meta:
        model = DailyStory
        fields = ["date", "story", "video", "featured_reason"]


class ChapterSearchResultSerializer(serializers.Serializer):
    """One chapter search hit — a lightweight, purpose-built shape (not the
    full ChapterSerializer, which is for the reader/admin and carries the
    entire chapter body). context["query"] (the search term) is required
    for the excerpt to be centered on the actual match."""

    story_slug = serializers.CharField(source="story.slug")
    story_title = serializers.CharField(source="story.title")
    story_cover_image = serializers.SerializerMethodField()
    chapter_slug = serializers.CharField(source="slug")
    chapter_title = serializers.CharField(source="title")
    excerpt = serializers.SerializerMethodField()

    def get_story_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.story.cover_image_file, obj.story.cover_image, request, size=CARD_COVER_SIZE)

    def get_excerpt(self, obj):
        return excerpt_at_query(obj, self.context.get("query", ""))


class AuthorDetailSerializer(AuthorSerializer):
    stories = serializers.SerializerMethodField()

    def get_stories(self, obj):
        stories = obj.stories.published().for_card_list().order_by("-site_published_date", "-id")
        stories = with_preferred_translation_only(stories)
        return StoryListSerializer(stories, many=True, context=self.context).data

    class Meta(AuthorSerializer.Meta):
        fields = AuthorSerializer.Meta.fields + ["stories"]


class ChapterListSerializer(serializers.ModelSerializer):
    download_size_bytes = serializers.SerializerMethodField()

    def get_download_size_bytes(self, obj):
        payload = {"id": str(obj.id), "title": obj.title, "order": obj.order, "content": obj.content, "slug": obj.slug}
        return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    class Meta:
        model = Chapter
        fields = ["id", "title", "order", "slug", "download_size_bytes"]


class ChapterSerializer(serializers.ModelSerializer):
    class Meta:
        model = Chapter
        fields = ["id", "title", "order", "content", "slug"]


# Timed cues may legitimately run a little past the probed audio duration
# (encoder padding, a trailing "[music]" cue). Anything beyond this margin is
# treated as a broken import and rejected.
CUE_DURATION_GRACE_MS = 2000


def validate_cue_sequence(cues, *, audio_duration_ms=None):
    """Validate an ordered list of cue dicts (each with order/start_ms/end_ms).

    Individual field checks (end > start, non-empty text) live on
    ``AudioTranscriptCueSerializer``; this covers the cross-cue invariants:
    strictly ascending unique order, no unexpected overlaps, and cues not
    running substantially beyond the known audio duration.
    """
    if not cues:
        return

    orders = [cue["order"] for cue in cues]
    if len(set(orders)) != len(orders):
        raise serializers.ValidationError("Cue order values must be unique.")

    previous_order = None
    previous_end = None
    for cue in cues:
        if previous_order is not None and cue["order"] <= previous_order:
            raise serializers.ValidationError("Cues must be provided in ascending order.")
        if previous_end is not None and cue["start_ms"] < previous_end:
            raise serializers.ValidationError(
                f"Cue {cue['order']} overlaps the previous cue."
            )
        previous_order = cue["order"]
        previous_end = cue["end_ms"]

    if audio_duration_ms is not None:
        last_end = cues[-1]["end_ms"]
        if last_end > audio_duration_ms + CUE_DURATION_GRACE_MS:
            raise serializers.ValidationError(
                "Cues extend substantially beyond the audio track's duration."
            )


class AudioTranscriptCueListSerializer(serializers.ListSerializer):
    def validate(self, cues):
        validate_cue_sequence(cues, audio_duration_ms=self.context.get("audio_duration_ms"))
        return cues


class AudioTranscriptCueSerializer(serializers.ModelSerializer):
    class Meta:
        model = AudioTranscriptCue
        fields = ["order", "start_ms", "end_ms", "text"]
        list_serializer_class = AudioTranscriptCueListSerializer

    def validate_text(self, value):
        if not value.strip():
            raise serializers.ValidationError("Cue text cannot be empty.")
        return value

    def validate(self, attrs):
        start_ms = attrs.get("start_ms", getattr(self.instance, "start_ms", None))
        end_ms = attrs.get("end_ms", getattr(self.instance, "end_ms", None))
        if start_ms is not None and end_ms is not None and end_ms <= start_ms:
            raise serializers.ValidationError({"end_ms": "End time must be after start time."})
        return attrs


def _resolve_transcript_synchronized(obj):
    """Story-detail querysets annotate ``_has_timed_cues`` to avoid an N+1;
    other call sites fall back to a direct existence check."""
    if not rich_text_has_content(obj.transcript):
        return False
    cached = getattr(obj, "_has_timed_cues", None)
    return cached if cached is not None else obj.transcript_cues.exists()


class AudioSerializer(serializers.ModelSerializer):
    download_size_bytes = serializers.IntegerField(source="file_size_bytes", read_only=True)
    has_transcript = serializers.SerializerMethodField()
    read_along_available = serializers.SerializerMethodField()
    transcript_synchronized = serializers.SerializerMethodField()

    def get_has_transcript(self, obj):
        return rich_text_has_content(obj.transcript)

    def get_read_along_available(self, obj):
        return bool(obj.audio_file) and self.get_has_transcript(obj)

    def get_transcript_synchronized(self, obj):
        return _resolve_transcript_synchronized(obj)

    class Meta:
        model = Audio
        fields = [
            "id", "title", "slug", "audio_file", "order", "download_size_bytes",
            "duration_seconds", "has_transcript", "read_along_available", "transcript_synchronized",
        ]
        read_only_fields = ["duration_seconds"]


class AudiobookSeriesSerializer(serializers.ModelSerializer):
    class Meta:
        model = AudiobookSeries
        fields = ["slug", "name", "description"]


class PublicAudiobookSerializer(serializers.ModelSerializer):
    title = serializers.SerializerMethodField()
    author = serializers.SerializerMethodField()
    language = serializers.SerializerMethodField()
    about = serializers.SerializerMethodField()
    cover_image = serializers.SerializerMethodField()
    genres = serializers.SerializerMethodField()
    series = serializers.SerializerMethodField()
    minutes = serializers.SerializerMethodField()
    has_read_along = serializers.SerializerMethodField()
    story = serializers.SerializerMethodField()

    def get_title(self, obj):
        return obj.effective_title()

    def get_author(self, obj):
        author = obj.effective_author()
        return author.name if author is not None else None

    def get_language(self, obj):
        return obj.effective_language()

    def get_about(self, obj):
        return obj.effective_about()

    def get_cover_image(self, obj):
        return obj.effective_cover(
            request=self.context.get("request"),
            size=AUDIOBOOK_COVER_SIZE,
            story_size=CARD_COVER_SIZE,
        )

    def get_genres(self, obj):
        return [genre.name for genre in obj.effective_genres()[:3]]

    def get_series(self, obj):
        cache = getattr(obj, "_prefetched_objects_cache", None)
        items = (
            list(cache["series_items"])
            if cache and "series_items" in cache
            else list(obj.series_items.select_related("series").order_by("order", "series__name"))
        )
        return [
            {
                "id": item.series_id,
                "title": item.series.name,
                "slug": item.series.slug,
                "order": item.order,
            }
            for item in items
        ]

    def get_minutes(self, obj):
        total = obj.total_duration_seconds
        if total is None or total <= 0:
            return None
        return math.ceil(total / 60)

    def get_has_read_along(self, obj):
        cache = getattr(obj, "_prefetched_objects_cache", None)
        rows = cache["tracks"] if cache and "tracks" in cache else obj.tracks.all()
        return any(track.audio_file and rich_text_has_content(track.transcript) for track in rows)

    def get_story(self, obj):
        if not obj.story_id:
            return None
        return {
            "id": obj.story.id,
            "slug": obj.story.slug,
            "title": obj.story.title,
        }

    class Meta:
        model = Audiobook
        fields = [
            "id",
            "slug",
            "title",
            "author",
            "narrator",
            "language",
            "about",
            "cover_image",
            "genres",
            "series",
            "track_count",
            "total_duration_seconds",
            "minutes",
            "has_read_along",
            "story",
            "created_at",
        ]


class AudiobookDetailSerializer(PublicAudiobookSerializer):
    tracks = serializers.SerializerMethodField()
    other_versions = serializers.SerializerMethodField()
    suggested = serializers.SerializerMethodField()
    series_context = serializers.SerializerMethodField()

    def get_tracks(self, obj):
        cache = getattr(obj, "_prefetched_objects_cache", None)
        rows = cache["tracks"] if cache and "tracks" in cache else obj.tracks.order_by("order")
        return AudioSerializer(rows, many=True, context=self.context).data

    def get_other_versions(self, obj):
        if not obj.story_id:
            return []
        siblings = (
            Audiobook.objects.published()
            .filter(story_id=obj.story_id)
            .exclude(pk=obj.pk)
            .select_related("story")
            .order_by("id")
        )
        return [
            {
                "slug": sib.slug,
                "title": sib.effective_title(),
                "narrator": sib.narrator,
                "total_duration_seconds": sib.total_duration_seconds,
            }
            for sib in siblings
        ]

    def get_series_context(self, obj):
        from django.db.models import Exists, OuterRef, Prefetch

        cache = getattr(obj, "_prefetched_objects_cache", None)
        own_items = (
            list(cache["series_items"])
            if cache and "series_items" in cache
            else list(obj.series_items.select_related("series").order_by("order", "series__name"))
        )
        if not own_items:
            return []

        has_playable = Exists(
            Audio.objects.filter(
                audiobook=OuterRef("audiobook_id"),
                audio_file__isnull=False,
            ).exclude(audio_file="")
        )
        from .models import audiobook_published_q

        result = []
        for own in own_items:
            sibling_items = (
                AudiobookSeriesItem.objects.filter(series_id=own.series_id)
                .exclude(audiobook_id=obj.pk)
                .filter(audiobook_published_q("audiobook"))
                .filter(has_playable)
                .select_related("audiobook", "audiobook__story", "audiobook__story__author", "audiobook__author")
                .prefetch_related(
                    "audiobook__genres",
                    "audiobook__story__genres",
                    "audiobook__tracks",
                    Prefetch(
                        "audiobook__series_items",
                        queryset=AudiobookSeriesItem.objects.select_related("series").order_by("order", "series__name"),
                    ),
                )
                .order_by("order", "audiobook__title")[:12]
            )
            others = [si.audiobook for si in sibling_items]
            result.append(
                {
                    "id": own.series_id,
                    "title": own.series.name,
                    "slug": own.series.slug,
                    "audiobooks": PublicAudiobookSerializer(others, many=True, context=self.context).data,
                }
            )
        return result

    def get_suggested(self, obj):
        from django.db.models import Exists, OuterRef, Prefetch

        has_playable = Exists(
            Audio.objects.filter(
                audiobook=OuterRef("pk"),
                audio_file__isnull=False,
            ).exclude(audio_file="")
        )
        base = (
            Audiobook.objects.published()
            .filter(has_playable)
            .exclude(pk=obj.pk)
            .select_related("story", "story__author", "author")
            .prefetch_related(
                "genres",
                "story__genres",
                "tracks",
                Prefetch(
                    "series_items",
                    queryset=AudiobookSeriesItem.objects.select_related("series").order_by("order", "series__name"),
                ),
            )
        )
        if obj.story_id:
            base = base.exclude(story_id=obj.story_id)

        genre_ids = [g.id for g in obj.effective_genres()]
        picked = []
        seen_ids = set()

        series_ids = list(obj.series_items.values_list("series_id", flat=True))
        if series_ids:
            for item in (
                base.filter(series_items__series_id__in=series_ids)
                .distinct()
                .order_by("-created_at", "-id")[:6]
            ):
                if item.pk not in seen_ids:
                    seen_ids.add(item.pk)
                    picked.append(item)

        if len(picked) < 6 and genre_ids:
            genre_matches = (
                base.exclude(pk__in=seen_ids)
                .filter(Q(genres__id__in=genre_ids) | Q(story__genres__id__in=genre_ids))
                .distinct()
                .order_by("-created_at", "-id")[: 6 - len(picked)]
            )
            for item in genre_matches:
                if item.pk not in seen_ids:
                    seen_ids.add(item.pk)
                    picked.append(item)

        if len(picked) < 6:
            fallback = base.exclude(pk__in=seen_ids).order_by("-created_at", "-id")[: 6 - len(picked)]
            for item in fallback:
                if item.pk not in seen_ids:
                    seen_ids.add(item.pk)
                    picked.append(item)

        return PublicAudiobookSerializer(picked, many=True, context=self.context).data

    class Meta(PublicAudiobookSerializer.Meta):
        fields = PublicAudiobookSerializer.Meta.fields + [
            "tracks",
            "other_versions",
            "series_context",
            "suggested",
        ]


class AudioListSerializer(serializers.ModelSerializer):
    has_transcript = serializers.SerializerMethodField()
    read_along_available = serializers.SerializerMethodField()
    transcript_synchronized = serializers.SerializerMethodField()

    def get_has_transcript(self, obj):
        return rich_text_has_content(obj.transcript)

    def get_read_along_available(self, obj):
        return bool(obj.audio_file) and self.get_has_transcript(obj)

    def get_transcript_synchronized(self, obj):
        return _resolve_transcript_synchronized(obj)

    class Meta:
        model = Audio
        fields = [
            "id", "title", "slug", "order", "has_transcript",
            "read_along_available", "transcript_synchronized",
        ]


class ReadAlongSerializer(serializers.BaseSerializer):
    """Dedicated representation; complete transcript HTML never enters normal story payloads."""

    def to_representation(self, audio):
        request = self.context.get("request")
        story = self.context["story"]

        audio_file_url = None
        if audio.audio_file:
            try:
                audio_file_url = audio.audio_file.url
            except (AttributeError, ValueError):
                audio_file_url = None
            if audio_file_url and request:
                audio_file_url = request.build_absolute_uri(audio_file_url)

        stream_url = None
        if audio.audio_file:
            stream_path = reverse(
                "story-audio-stream",
                kwargs={"slug": story.slug, "audio_slug": audio.slug},
            )
            stream_url = request.build_absolute_uri(stream_path) if request else stream_path
        has_transcript = rich_text_has_content(audio.transcript)
        transcript_html = sanitize_reader_html(audio.transcript) if has_transcript else ""

        # `transcript_cues` is prefetched (ordered) by the read_along view.
        cue_payload = [
            {
                "id": cue.id,
                "start_seconds": round(cue.start_ms / 1000, 3),
                "end_seconds": round(cue.end_ms / 1000, 3),
                "text": cue.text,
            }
            for cue in audio.transcript_cues.all()
        ]
        synchronized = has_transcript and bool(cue_payload)

        return {
            "story": {
                "id": story.id,
                "title": story.title,
                "slug": story.slug,
                "language": story.language,
                "story_type": story.story_type.name,
                "cover_image": get_cover_image_url(
                    story.cover_image_file, story.cover_image, request, size=LARGE_COVER_SIZE
                ),
                "author": (
                    {"id": story.author.id, "name": story.author.name}
                    if story.author_id
                    else None
                ),
            },
            "audio": {
                "id": audio.id,
                "title": audio.title,
                "slug": audio.slug,
                "order": audio.order,
                "audio_file": audio_file_url,
                "stream_url": stream_url,
                "duration_seconds": audio.duration_seconds,
                "download_size_bytes": audio.file_size_bytes,
                "has_transcript": has_transcript,
                "read_along_available": bool(audio.audio_file) and has_transcript,
                "transcript_synchronized": synchronized,
            },
            "transcript": {
                "html": transcript_html,
                "state": (
                    "empty"
                    if not has_transcript
                    else "synchronized" if synchronized else "unsynchronized"
                ),
                "synchronized": synchronized,
                "cues": cue_payload,
                "default_offset_seconds": round(audio.read_along_offset_ms / 1000, 3),
            },
            "navigation": {
                "previous_audio_slug": self.context.get("previous_audio_slug"),
                "next_audio_slug": self.context.get("next_audio_slug"),
            },
        }


class VideoSerializer(serializers.ModelSerializer):
    cover_image = serializers.SerializerMethodField()
    display_title = serializers.SerializerMethodField()

    def get_display_title(self, obj):
        return (obj.display_title or "").strip() or obj.title

    def get_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.cover_image_file, None, request, size=VIDEO_COVER_SIZE)

    class Meta:
        model = Video
        fields = [
            "id",
            "title",
            "display_title",
            "slug",
            "youtube_id",
            "order",
            "duration_seconds",
            "aspect_ratio",
            "cover_image",
        ]


class PublicVideoSerializer(serializers.ModelSerializer):
    """Watch-page card/detail shape. `thumbnail` is the video's own cover image
    when set, otherwise YouTube's default thumbnail."""

    thumbnail = serializers.SerializerMethodField()
    cover_image = serializers.SerializerMethodField()
    story = serializers.SerializerMethodField()
    video_type = serializers.SerializerMethodField()
    display_title = serializers.SerializerMethodField()
    series = serializers.SerializerMethodField()
    other_versions = serializers.SerializerMethodField()
    description = serializers.SerializerMethodField()

    def get_display_title(self, obj):
        return (obj.display_title or "").strip() or obj.title

    def get_series(self, obj):
        if obj.series_id is None:
            return None
        return {"slug": obj.series.slug, "name": obj.series.name, "layout": obj.series.layout}

    def get_video_type(self, obj):
        if obj.video_type is None:
            return None
        return {"id": obj.video_type.id, "name": obj.video_type.name}

    def get_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.cover_image_file, None, request, size=VIDEO_COVER_SIZE)

    def get_thumbnail(self, obj):
        return self.get_cover_image(obj) or f"https://i.ytimg.com/vi/{obj.youtube_id}/hqdefault.jpg"

    def get_story(self, obj):
        if obj.story_id is None:
            return None
        audios = list(obj.story.audios.all())
        return {
            "id": obj.story.id,
            "title": obj.story.title,
            "slug": obj.story.slug,
            "author": obj.story.author.name if obj.story.author_id else "",
            "formats": {
                "read": bool(obj.story.chapters.exists() or obj.story.pdf_file or obj.story.epub_file),
                "listen": bool(audios),
                "read_along": any(audio.audio_file and rich_text_has_content(audio.transcript) for audio in audios),
            },
        }

    def get_description(self, obj):
        if obj.story_id is None:
            return ""
        value = obj.story.about or obj.story.summary or ""
        return strip_tags(value).strip()

    def get_other_versions(self, obj):
        if obj.story_id is None:
            return []
        prefetched = getattr(obj.story, "home_section_videos", None)
        if prefetched is None:
            versions = obj.story.videos.exclude(pk=obj.pk).select_related("series").order_by("order", "id")
        else:
            versions = (video for video in prefetched if video.pk != obj.pk)
        return [
            {
                "id": video.id,
                "slug": video.slug,
                "display_title": (video.display_title or "").strip() or video.title,
                "duration_seconds": video.duration_seconds,
                "series_name": video.series.name if video.series_id else "",
            }
            for video in versions
        ]

    class Meta:
        model = Video
        fields = [
            "id",
            "title",
            "display_title",
            "slug",
            "youtube_id",
            "duration_seconds",
            "aspect_ratio",
            "cover_image",
            "thumbnail",
            "story",
            "video_type",
            "series",
            "description",
            "other_versions",
            "created_at",
        ]


class VideoSeriesSerializer(serializers.ModelSerializer):
    class Meta:
        model = VideoSeries
        fields = ["id", "name", "slug", "description", "order", "layout", "is_story_content", "is_active"]


def similar_stories_candidates(story):
    """Shared 'similar to `story`' candidate query — genre/author/
    story_type/language overlap, excluding its own translation group. Used
    by StoryDetailSerializer.get_similar_stories (generic, no
    personalization) and apps.users.recommendations.recommend_because_finished
    (personalized, re-ranked toward a specific user's taste)."""
    genre_ids = list(story.genres.values_list("id", flat=True))
    matching = Q(story_type=story.story_type) | Q(language=story.language)
    if genre_ids:
        matching |= Q(genres__id__in=genre_ids)
    if story.author_id:
        matching |= Q(author_id=story.author_id)

    candidates = Story.objects.published().select_related("author").filter(matching).exclude(
        translation_group=story.translation_group
    )
    candidates = with_preferred_translation_only(candidates).select_related(
        "story_type"
    ).prefetch_related("genres", "categories", "audios", "videos").annotate(
        shared_genres=Count(
            "genres",
            filter=Q(genres__id__in=genre_ids),
            distinct=True,
        ),
        _reviews_count=Count("reviews", distinct=True),
        _favorites_count=Count("favorites", distinct=True),
        same_author=Case(
            *(
                [When(author_id=story.author_id, then=Value(1))]
                if story.author_id
                else []
            ),
            default=Value(0),
            output_field=IntegerField(),
        ),
        same_story_type=Case(
            When(story_type=story.story_type, then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        ),
        same_language=Case(
            When(language=story.language, then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        ),
    )
    return candidates, genre_ids


class StoryDetailSerializer(serializers.ModelSerializer):
    cover_image = serializers.SerializerMethodField()
    site_theme = serializers.SerializerMethodField()
    pdf_file = serializers.SerializerMethodField()
    epub_file = serializers.SerializerMethodField()
    story_type = serializers.CharField(source="story_type.name", read_only=True)
    genres = GenreSerializer(many=True, read_only=True)
    categories = CategorySerializer(many=True, read_only=True)
    # Nested (with stories_count) rather than the default PK list: the story
    # page renders these as badges that link out to /tag|/theme only when the
    # tag/theme has other published stories (stories_count > 1).
    tags = TagSerializer(many=True, read_only=True)
    themes = ThemeSerializer(many=True, read_only=True)
    author = AuthorSerializer(read_only=True)
    submitted_by = serializers.SerializerMethodField()
    chapter_count = serializers.SerializerMethodField()
    reviews_count = serializers.SerializerMethodField()
    is_favorite = serializers.SerializerMethodField()
    favorites_count = serializers.SerializerMethodField()
    chapters = ChapterListSerializer(many=True, read_only=True)
    audios = AudioSerializer(many=True, read_only=True)
    audiobooks = serializers.SerializerMethodField()
    videos = VideoSerializer(many=True, read_only=True)
    translations = serializers.SerializerMethodField()
    reading_time_minutes = serializers.SerializerMethodField()
    listening_time_minutes = serializers.SerializerMethodField()
    audio_total_seconds = serializers.SerializerMethodField()
    watch_time_minutes = serializers.SerializerMethodField()
    published_date_label = serializers.SerializerMethodField()
    pdf_size_bytes = serializers.SerializerMethodField()
    epub_size_bytes = serializers.SerializerMethodField()
    similar_stories = serializers.SerializerMethodField()

    @staticmethod
    def _file_size(file_field):
        try:
            return file_field.size if file_field else 0
        except Exception:
            return 0

    def get_pdf_size_bytes(self, obj):
        return self._file_size(obj.pdf_file)

    def get_epub_size_bytes(self, obj):
        return self._file_size(obj.epub_file)

    def get_chapter_count(self, obj):
        return obj.chapters.count()

    def get_published_date_label(self, obj):
        original = obj.original_published_date_display()
        if original:
            return original
        if obj.site_published_date:
            return f"{obj.site_published_date:%B} {obj.site_published_date.day}, {obj.site_published_date.year}"
        return None

    def get_reading_time_minutes(self, obj):
        return reading_time.story_reading_minutes(obj)

    def get_listening_time_minutes(self, obj):
        return reading_time.story_listening_minutes(obj.audios.all())

    def get_audio_total_seconds(self, obj):
        durations = [
            float(audio.duration_seconds)
            for audio in obj.audios.all()
            if audio.duration_seconds is not None and audio.duration_seconds > 0
        ]
        return sum(durations) if durations else None

    def get_watch_time_minutes(self, obj):
        return reading_time.story_watch_minutes(obj.videos.all())

    def get_translations(self, obj):
        siblings = (
            Story.objects.filter(published_story_q(), translation_group=obj.translation_group)
            .exclude(pk=obj.pk)
            .only("id", "slug", "language", "title")
            .order_by("language")
        )
        return [
            {"id": sibling.id, "slug": sibling.slug, "language": sibling.language, "title": sibling.title}
            for sibling in siblings
        ]

    def get_similar_stories(self, obj):
        candidates, _ = similar_stories_candidates(obj)
        candidates = candidates.order_by(
            "-shared_genres",
            "-same_author",
            "-same_story_type",
            "-same_language",
            "-rating",
            "-views",
            "-id",
        )[:6]

        return StoryListSerializer(candidates, many=True, context=self.context).data
    
    def get_reviews_count(self, obj):
        return obj.reviews.count()

    def get_is_favorite(self, obj):
        request = self.context.get("request")
        if not request or not request.user or not request.user.is_authenticated:
            return False
        return obj.favorites.filter(user=request.user).exists()

    def get_favorites_count(self, obj):
        return obj.favorites.count()

    def get_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.cover_image_file, obj.cover_image, request, size=LARGE_COVER_SIZE)

    def get_pdf_file(self, obj):
        if not obj.pdf_file:
            return None
        request = self.context.get("request")
        if request:
            return request.build_absolute_uri(obj.pdf_file.url)
        return obj.pdf_file.url

    def get_epub_file(self, obj):
        if not obj.epub_file:
            return None
        request = self.context.get("request")
        if request:
            return request.build_absolute_uri(obj.epub_file.url)
        return obj.epub_file.url

    def get_submitted_by(self, obj):
        if not obj.submitted_by:
            return None
        return StoryUserSerializer(obj.submitted_by).data

    def get_audiobooks(self, obj):
        cache = getattr(obj, "_prefetched_objects_cache", None)
        if cache and "published_audiobooks" in cache:
            rows = cache["published_audiobooks"]
        else:
            from django.db.models import Exists, OuterRef

            has_playable = Exists(
                Audio.objects.filter(
                    audiobook=OuterRef("pk"),
                    audio_file__isnull=False,
                ).exclude(audio_file="")
            )
            rows = list(
                obj.audiobooks.published()
                .filter(has_playable)
                .order_by("id")
            )
        return [
            {
                "slug": ab.slug,
                "title": ab.effective_title(),
                "narrator": ab.narrator,
                "total_duration_seconds": ab.total_duration_seconds,
            }
            for ab in rows
        ]

    class Meta:
        model = Story
        fields = [
            "id",
            "title",
            "slug",
            "about",
            "summary",
            "retrospective",
            "genres",
            "categories",
            "story_type",
            "language",
            "translations",
            "author",
            "submitted_by",
            "original_published_year",
            "original_published_month",
            "original_published_day",
            "site_published_date",
            "published_date_label",
            "cover_image",
            "external_link",
            "link_note",
            "link_label",
            "pdf_file",
            "epub_file",
            "pdf_size_bytes",
            "epub_size_bytes",
            "is_completed",
            "is_original",
            "tags",
            "themes",
            "rating",
            "views",
            "reviews_count",
            "is_favorite",
            "favorites_count",
            "chapter_count",
            "chapters",
            "audios",
            "audiobooks",
            "videos",
            "has_audio",
            "has_video",
            "reading_time_minutes",
            "listening_time_minutes",
            "audio_total_seconds",
            "watch_time_minutes",
            "similar_stories",
            "site_theme",
        ]

    def get_site_theme(self, obj):
        """The look chosen for this story's page, in the same shape as a live
        site theme, or None. Whole-site scope: on the story's page it applies
        to everything, whatever page selection the theme has elsewhere."""
        if obj.site_theme_id is None:
            return None
        # Imported here: apps.pages.serializers imports this module.
        from apps.pages.serializers import public_site_theme_payload

        return {**public_site_theme_payload(obj.site_theme), "apply_to": "site", "page_paths": []}


class ReviewUserSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    username = serializers.CharField()


class ReviewSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()

    def get_user(self, obj):
        return ReviewUserSerializer(obj.user).data

    class Meta:
        model = Review
        fields = ["id", "user", "rating", "comment", "created_at", "updated_at"]


class ReviewWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Review
        fields = ["rating", "comment"]


class SubmissionSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)
    # Wire format stays a plain name string (not an id) — the public
    # submission form only ever offers a live-fetched list of existing
    # StoryType names to pick from, never creates a new one, so there's no
    # need to expose ids here at all.
    story_type = serializers.SlugRelatedField(slug_field="name", queryset=StoryType.objects.all())
    genres = serializers.PrimaryKeyRelatedField(
        queryset=Genre.objects.all(), many=True
    )
    cover_image = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )

    class Meta:
        model = Submission
        fields = [
            "id",
            "title",
            "about",
            "content",
            "story_type",
            "language",
            "genres",
            "cover_image",
            "cover_image_file",
            "notes",
            "pdf_file",
            "epub_file",
            "status",
            "reviewer_notes",
            "published_story",
            "created_at",
            "updated_at",
            "user_email",
        ]
        read_only_fields = [
            "status",
            "reviewer_notes",
            "published_story",
            "created_at",
            "updated_at",
            "user_email",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.cover_image_file:
            request = self.context.get("request")
            if request:
                data["cover_image"] = request.build_absolute_uri(instance.cover_image_file.url)
            else:
                data["cover_image"] = instance.cover_image_file.url
        else:
            data["cover_image"] = instance.cover_image or ""
        return data

    def validate_pdf_file(self, value):
        if value and not value.name.lower().endswith(".pdf"):
            raise serializers.ValidationError("Only PDF files are allowed.")
        return value

    def validate_epub_file(self, value):
        if value and not value.name.lower().endswith(".epub"):
            raise serializers.ValidationError("Only EPUB files are allowed.")
        return value

    def create(self, validated_data):
        genres = validated_data.pop("genres", [])
        submission = Submission.objects.create(user=self.context["request"].user, **validated_data)
        submission.genres.set(genres)
        return submission


class SubmissionListSerializer(serializers.ModelSerializer):
    genres = GenreSerializer(many=True, read_only=True)
    cover_image = serializers.SerializerMethodField()
    story_type = serializers.CharField(source="story_type.name", read_only=True)

    class Meta:
        model = Submission
        fields = [
            "id",
            "title",
            "story_type",
            "language",
            "genres",
            "cover_image",
            "status",
            "reviewer_notes",
            "published_story",
            "reviewed_at",
            "created_at",
            "updated_at",
        ]

    def get_cover_image(self, obj):
        if obj.cover_image_file:
            request = self.context.get("request")
            if request:
                return request.build_absolute_uri(obj.cover_image_file.url)
            return obj.cover_image_file.url
        return obj.cover_image or ""


class StoryAdminSerializer(serializers.ModelSerializer):
    # Sentinel distinguishing "leave cached_file_reading_minutes untouched"
    # from a legitimate computed value of None (no words found, format not
    # parseable, etc.) — see _file_reading_minutes_for_upload.
    _CACHE_UNCHANGED = object()

    author = serializers.PrimaryKeyRelatedField(
        queryset=Author.objects.all(), required=False, allow_null=True
    )
    story_type = serializers.PrimaryKeyRelatedField(queryset=StoryType.objects.all())
    # The story editor sends "" for "no theme" (multipart form); DRF turns
    # that into None for a nullable relation.
    site_theme = serializers.PrimaryKeyRelatedField(
        queryset=SiteTheme.objects.all(), required=False, allow_null=True
    )
    genres = serializers.PrimaryKeyRelatedField(
        queryset=Genre.objects.all(), many=True, required=False
    )
    categories = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(), many=True, required=False
    )
    tags = serializers.PrimaryKeyRelatedField(
        queryset=Tag.objects.all(), many=True, required=False
    )
    cover_image = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    remove_cover_image_file = serializers.BooleanField(required=False, write_only=True)
    remove_pdf_file = serializers.BooleanField(required=False, write_only=True)
    remove_epub_file = serializers.BooleanField(required=False, write_only=True)
    cover_image_url = serializers.SerializerMethodField(read_only=True)
    pdf_file_url = serializers.SerializerMethodField(read_only=True)
    epub_file_url = serializers.SerializerMethodField(read_only=True)
    submitted_by = serializers.SerializerMethodField(read_only=True)
    source = serializers.SerializerMethodField(read_only=True)
    translations = serializers.SerializerMethodField(read_only=True)
    published_date_label = serializers.SerializerMethodField(read_only=True)
    chapter_count = serializers.SerializerMethodField(read_only=True)
    audio_count = serializers.SerializerMethodField(read_only=True)
    video_count = serializers.SerializerMethodField(read_only=True)

    # The admin list annotates these (StoryAdminViewSet.get_queryset) so a page of
    # stories costs one query, not three per row; single-object paths fall back to a count.
    def get_chapter_count(self, obj):
        annotated = getattr(obj, "_chapter_count", None)
        return annotated if annotated is not None else obj.chapters.count()

    def get_audio_count(self, obj):
        annotated = getattr(obj, "_audio_count", None)
        return annotated if annotated is not None else obj.audios.count()

    def get_video_count(self, obj):
        annotated = getattr(obj, "_video_count", None)
        return annotated if annotated is not None else obj.videos.count()

    def get_published_date_label(self, obj):
        original = obj.original_published_date_display()
        if original:
            return original
        if obj.site_published_date:
            return f"{obj.site_published_date:%B} {obj.site_published_date.day}, {obj.site_published_date.year}"
        return None

    def get_translations(self, obj):
        batched = self.context.get("translations_by_group")
        if batched is not None:
            # The admin list fetches every page's siblings in one query.
            return [
                {"id": s.id, "slug": s.slug, "language": s.language, "title": s.title}
                for s in batched.get(obj.translation_group, [])
                if s.id != obj.id
            ]
        siblings = (
            Story.objects.filter(translation_group=obj.translation_group)
            .exclude(pk=obj.pk)
            .only("id", "slug", "language", "title")
            .order_by("language")
        )
        return [
            {"id": sibling.id, "slug": sibling.slug, "language": sibling.language, "title": sibling.title}
            for sibling in siblings
        ]

    # The admin form submits these as multipart FormData, where "clear this
    # optional value" naturally comes through as an empty string rather than
    # omitting the key — but DRF's Date/DateTime/IntegerField only treats an
    # actual None as "no value" and rejects "" as an invalid format.
    # Normalizing empty strings to None here (before field validation) lets
    # clearing any of these fields actually work instead of erroring.
    CLEARABLE_DATE_FIELDS = (
        "original_published_year",
        "original_published_month",
        "original_published_day",
        "site_published_date",
        "publish_at",
    )

    def to_internal_value(self, data):
        if isinstance(data, QueryDict):
            # QueryDict.copy() performs a deep copy. On multipart requests that
            # attempts to pickle open UploadedFile streams, which raises on
            # Python 3.14. Preserve repeated form fields with a shallow copy.
            normalized = QueryDict("", mutable=True, encoding=data.encoding)
            for key in data:
                normalized.setlist(key, list(data.getlist(key)))
            data = normalized
        elif hasattr(data, "copy"):
            data = data.copy()

        if hasattr(data, "get"):
            for field_name in self.CLEARABLE_DATE_FIELDS:
                if data.get(field_name) == "":
                    data[field_name] = None
        return super().to_internal_value(data)

    class Meta:
        model = Story
        fields = [
            "id",
            "title",
            "slug",
            "about",
            "summary",
            "summary_status",
            "summary_source",
            "summary_confident",
            "summary_confidence_note",
            "summary_error",
            "retrospective",
            "retrospective_status",
            "retrospective_source",
            "retrospective_confident",
            "retrospective_confidence_note",
            "retrospective_error",
            "story_type",
            "site_theme",
            "language",
            "country",
            "translations",
            "author",
            "submitted_by",
            "original_published_year",
            "original_published_month",
            "original_published_day",
            "published_date_label",
            "site_published_date",
            "is_published",
            "publish_at",
            "chapter_count",
            "audio_count",
            "video_count",
            "cover_image",
            "cover_image_file",
            "remove_cover_image_file",
            "cover_image_url",
            "pdf_file",
            "remove_pdf_file",
            "pdf_file_url",
            "epub_file",
            "remove_epub_file",
            "epub_file_url",
            "cached_file_reading_minutes",
            "external_link",
            "link_note",
            "link_label",
            "is_completed",
            "is_original",
            "show_in_nepali_site",
            "genres",
            "categories",
            "tags",
            "themes",
            "rating",
            "views",
            "source",
        ]
        read_only_fields = [
            "rating", "views", "cached_file_reading_minutes",
            "summary_status", "summary_source", "summary_confident", "summary_confidence_note", "summary_error",
            "retrospective_status", "retrospective_source", "retrospective_confident",
            "retrospective_confidence_note", "retrospective_error",
        ]
        # slug isn't required at the request level — validate() below auto-generates
        # it from the title when omitted, but that only runs after field-level
        # validation, so `slug` must not be marked required there.
        extra_kwargs = {"slug": {"required": False}}

    def get_submitted_by(self, obj):
        if not obj.submitted_by:
            return None
        return StoryUserSerializer(obj.submitted_by).data

    def get_audiobooks(self, obj):
        cache = getattr(obj, "_prefetched_objects_cache", None)
        if cache and "published_audiobooks" in cache:
            rows = cache["published_audiobooks"]
        else:
            from django.db.models import Exists, OuterRef

            has_playable = Exists(
                Audio.objects.filter(
                    audiobook=OuterRef("pk"),
                    audio_file__isnull=False,
                ).exclude(audio_file="")
            )
            rows = list(
                obj.audiobooks.published()
                .filter(has_playable)
                .order_by("id")
            )
        return [
            {
                "slug": ab.slug,
                "title": ab.effective_title(),
                "narrator": ab.narrator,
                "total_duration_seconds": ab.total_duration_seconds,
            }
            for ab in rows
        ]

    def get_source(self, obj):
        try:
            submission = obj.submission
        except Submission.DoesNotExist:
            return "admin"
        return "submission" if submission else "admin"

    def _build_unique_slug(self, title: str, instance=None) -> str:
        base_slug = slugify(title) or "story"
        slug = base_slug
        suffix = 2
        queryset = Story.objects.all()
        if instance is not None:
            queryset = queryset.exclude(pk=instance.pk)
        while queryset.filter(slug=slug).exists():
            slug = f"{base_slug}-{suffix}"
            suffix += 1
        return slug

    def validate_pdf_file(self, value):
        if value and not value.name.lower().endswith(".pdf"):
            raise serializers.ValidationError("Only PDF files are allowed.")
        return value

    def validate_epub_file(self, value):
        if value and not value.name.lower().endswith(".epub"):
            raise serializers.ValidationError("Only EPUB files are allowed.")
        return value

    def validate(self, attrs):
        title = attrs.get("title") or getattr(self.instance, "title", "")
        slug = attrs.get("slug")
        if not slug and title:
            attrs["slug"] = self._build_unique_slug(title, self.instance)

        # Only meaningful in combination — a day without a month, or a month
        # without a year, can't be formatted into anything sensible.
        year = attrs.get("original_published_year", getattr(self.instance, "original_published_year", None))
        month = attrs.get("original_published_month", getattr(self.instance, "original_published_month", None))
        day = attrs.get("original_published_day", getattr(self.instance, "original_published_day", None))
        if month and not year:
            raise serializers.ValidationError({"original_published_month": "Requires the year to also be set."})
        if day and not month:
            raise serializers.ValidationError({"original_published_day": "Requires the month to also be set."})
        if year and month and day:
            try:
                date(year, month, day)
            except ValueError:
                raise serializers.ValidationError(
                    {"original_published_day": "This is not a valid calendar date."}
                )

        return attrs

    def get_cover_image_url(self, obj):
        if obj.cover_image_file:
            request = self.context.get("request")
            return request.build_absolute_uri(obj.cover_image_file.url) if request else obj.cover_image_file.url
        return obj.cover_image or ""

    def get_pdf_file_url(self, obj):
        if not obj.pdf_file:
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(obj.pdf_file.url) if request else obj.pdf_file.url

    def get_epub_file_url(self, obj):
        if not obj.epub_file:
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(obj.epub_file.url) if request else obj.epub_file.url

    # Computes the epub/pdf-derived reading-time estimate from whichever file
    # was *just uploaded this request* — never from a file already sitting in
    # remote storage, which would mean fetching it back over the network (see
    # reading_time.py's module docstring). new_epub/new_pdf are the local,
    # not-yet-saved upload objects from validated_data.
    def _file_reading_minutes_for_upload(self, new_epub, new_pdf, epub_survives, pdf_survives):
        if new_epub is not None:
            raw_bytes = reading_time.read_local_upload_bytes(new_epub)
            return reading_time.epub_minutes_from_bytes(raw_bytes) if raw_bytes is not None else None
        if new_pdf is not None and not epub_survives:
            raw_bytes = reading_time.read_local_upload_bytes(new_pdf)
            return reading_time.pdf_minutes_from_bytes(raw_bytes) if raw_bytes is not None else None
        if not epub_survives and not pdf_survives:
            return None
        # A file was removed/replaced but whatever's left (an unchanged epub
        # or pdf) wasn't re-uploaded this request — recomputing it would mean
        # fetching it back from remote storage, which this cache exists to
        # avoid, so the previous estimate is left in place instead.
        return self._CACHE_UNCHANGED

    def update(self, instance, validated_data):
        remove_cover_image_file = bool(validated_data.pop("remove_cover_image_file", False))
        remove_pdf_file = bool(validated_data.pop("remove_pdf_file", False))
        remove_epub_file = bool(validated_data.pop("remove_epub_file", False))

        if remove_cover_image_file and instance.cover_image_file:
            instance.cover_image_file.delete(save=False)
            instance.cover_image_file = None
        if remove_pdf_file and instance.pdf_file:
            instance.pdf_file.delete(save=False)
            instance.pdf_file = None
        if remove_epub_file and instance.epub_file:
            instance.epub_file.delete(save=False)
            instance.epub_file = None

        cached_minutes = self._file_reading_minutes_for_upload(
            validated_data.get("epub_file"),
            validated_data.get("pdf_file"),
            epub_survives=bool(instance.epub_file),
            pdf_survives=bool(instance.pdf_file),
        )
        if cached_minutes is not self._CACHE_UNCHANGED:
            validated_data["cached_file_reading_minutes"] = cached_minutes

        return super().update(instance, validated_data)

    def create(self, validated_data):
        # These flags are only meaningful for updates and are not model fields.
        validated_data.pop("remove_cover_image_file", None)
        validated_data.pop("remove_pdf_file", None)
        validated_data.pop("remove_epub_file", None)

        new_epub = validated_data.get("epub_file")
        new_pdf = validated_data.get("pdf_file")
        cached_minutes = self._file_reading_minutes_for_upload(
            new_epub, new_pdf, epub_survives=bool(new_epub), pdf_survives=bool(new_pdf)
        )
        if cached_minutes is not self._CACHE_UNCHANGED:
            validated_data["cached_file_reading_minutes"] = cached_minutes

        return super().create(validated_data)


class ChapterAdminSerializer(serializers.ModelSerializer):
    def _build_unique_slug(self, story, title: str, instance=None) -> str:
        base_slug = slugify(title) or "chapter"
        slug = base_slug
        suffix = 2
        queryset = Chapter.objects.filter(story=story)
        if instance is not None:
            queryset = queryset.exclude(pk=instance.pk)
        while queryset.filter(slug=slug).exists():
            slug = f"{base_slug}-{suffix}"
            suffix += 1
        return slug

    def validate(self, attrs):
        story = attrs.get("story") or getattr(self.instance, "story", None)
        title = attrs.get("title") or getattr(self.instance, "title", "")
        slug = attrs.get("slug")

        if title and (slug is None or str(slug).strip() == ""):
            attrs["slug"] = self._build_unique_slug(story, title, self.instance)
        return attrs

    class Meta:
        model = Chapter
        fields = ["id", "story", "title", "slug", "content", "order"]


class EpubImportJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = EpubImportJob
        fields = [
            "id", "story", "status", "error_message", "chapters_created",
            "created_at", "updated_at",
        ]
        read_only_fields = fields


class BookFetchJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = BookFetchJob
        fields = [
            "id", "requested_count", "created_count", "skipped_count", "status", "error_message",
            "created_at", "updated_at",
        ]
        read_only_fields = fields


class PromptSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = PromptSettings
        fields = [
            "summary_instructions", "summary_model",
            "retrospective_instructions", "retrospective_model",
            "excerpt_instructions", "excerpt_model",
            "book_fetch_instructions", "book_fetch_model",
        ]


class AdminHeroTemplateSerializer(serializers.ModelSerializer):
    """Every editable field flat, as the admin form edits them. `is_default`
    is read-only here — it moves between templates through the viewset's
    set-default action, so the single-default constraint is never tripped by
    a plain form save."""

    status = serializers.SerializerMethodField()

    def get_status(self, obj):
        now = self.context.get("now") or timezone.now()
        if obj.pk == self.context.get("current_id"):
            return "live"
        if obj.starts_at and obj.starts_at > now:
            return "scheduled"
        if obj.ends_at and obj.ends_at <= now:
            return "ended"
        return "idle"

    def validate(self, attrs):
        # DRF never calls full_clean(), so run the model's cross-field rules
        # (schedule window, overlaps, CTA url, icon list) on the merged result.
        instance = HeroTemplate(**{**self._current_values(), **attrs})
        try:
            instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict)
        return attrs

    def _current_values(self):
        if not self.instance:
            return {}
        return {
            field.name: getattr(self.instance, field.name)
            for field in HeroTemplate._meta.concrete_fields
        }

    class Meta:
        model = HeroTemplate
        exclude = ["created_at"]
        read_only_fields = ["is_default", "updated_at"]
        # The two title parts render side by side; a trailing space is how an
        # editor separates "Spooky " + "Stories" rather than a "WorldStories" wordmark.
        extra_kwargs = {"title_prefix": {"trim_whitespace": False}}


def serialize_hero(template, live_stats):
    """The public shape of a hero template, with each stat resolved to the
    number or text the homepage should print. Numbers stay numbers so the
    frontend can abbreviate them (12.3K) the same way it always has."""
    if template is None:
        return None

    stats = []
    for source, label, value in template.stats():
        if not template.show_stats or not label:
            continue
        stats.append(
            {
                "label": label,
                "value": value if source == HeroTemplate.STAT_CUSTOM else live_stats.get(source, 0),
            }
        )

    return {
        "id": template.id,
        "title": {
            "prefix": template.title_prefix,
            "highlight": template.title_highlight,
            "highlight_from": template.title_highlight_from,
            "highlight_to": template.title_highlight_to,
        },
        "description": template.description,
        "typography": {
            "title_font": template.title_font,
            "title_size": template.title_size,
            "title_weight": template.title_weight,
            "title_letter_spacing": template.title_letter_spacing,
            "title_uppercase": template.title_uppercase,
            "title_italic": template.title_italic,
            "body_font": template.body_font,
            "description_size": template.description_size,
            "cta_uppercase": template.cta_uppercase,
        },
        "info_lines": [
            {"icon": icon, "text": text}
            for icon, text in (
                (template.info_line_1_icon, template.info_line_1_text),
                (template.info_line_2_icon, template.info_line_2_text),
            )
            if template.show_info_lines and text
        ],
        "stats": stats,
        "cta": {
            "label": template.cta_label,
            "url": template.cta_url,
            "bg_from": template.cta_bg_from,
            "bg_to": template.cta_bg_to,
            "text_color": template.cta_text_color,
        },
        "background": {
            "color": template.background_color,
            "image": template.background_image,
            "accent": template.accent_color,
            "animation": template.animation_preset,
            "icons": template.animation_icons,
        },
    }


class LinkedStorySummarySerializer(serializers.ModelSerializer):
    cover_image = serializers.SerializerMethodField()
    author = serializers.SerializerMethodField()
    story_type = serializers.CharField(source="story_type.name", read_only=True)

    def get_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.cover_image_file, obj.cover_image, request, size=CARD_COVER_SIZE)

    def get_author(self, obj):
        return obj.author.name if obj.author_id else None

    class Meta:
        model = Story
        fields = ["id", "slug", "title", "cover_image", "author", "story_type", "language"]


class FeaturedStoryAdminSerializer(serializers.ModelSerializer):
    """Light picker/list shape for the admin Featured Stories screen — not the
    heavy StoryAdminSerializer, and not the public FeaturedStorySerializer
    (which needs the full card fields for the homepage hero itself)."""

    cover_image = serializers.SerializerMethodField()
    author = serializers.SerializerMethodField()

    def get_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.cover_image_file, obj.cover_image, request, size=CARD_COVER_SIZE)

    def get_author(self, obj):
        return obj.author.name if obj.author_id else None

    class Meta:
        model = Story
        fields = ["id", "title", "slug", "cover_image", "author", "is_published", "featured_rank"]


class FeaturedVideoAdminSerializer(serializers.ModelSerializer):
    """Admin Featured lineup row for a video — same keys as
    FeaturedStoryAdminSerializer so the screen can treat both alike."""

    kind = serializers.SerializerMethodField()
    cover_image = serializers.SerializerMethodField()
    author = serializers.SerializerMethodField()
    is_published = serializers.SerializerMethodField()

    def get_kind(self, obj):
        return "video"

    def get_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.cover_image_file, None, request, size=VIDEO_COVER_SIZE) or (
            f"https://i.ytimg.com/vi/{obj.youtube_id}/hqdefault.jpg"
        )

    def get_author(self, obj):
        # Shown under the title: the story it belongs to, else its type.
        if obj.story_id:
            return obj.story.title
        return obj.video_type.name if obj.video_type_id else None

    def get_is_published(self, obj):
        # "Watchable": standalone, or its story is live.
        return obj.story_id is None or Story.objects.published().filter(pk=obj.story_id).exists()

    class Meta:
        model = Video
        fields = ["id", "kind", "title", "slug", "cover_image", "author", "is_published", "featured_rank"]


class DailyStoryAdminSerializer(serializers.ModelSerializer):
    story_detail = FeaturedStoryAdminSerializer(source="story", read_only=True)
    video_detail = FeaturedVideoAdminSerializer(source="video", read_only=True)

    class Meta:
        model = DailyStory
        fields = ["date", "story", "story_detail", "video", "video_detail", "featured_reason", "active"]
        extra_kwargs = {"story": {"required": False, "allow_null": True}, "video": {"required": False, "allow_null": True}}

    def validate(self, attrs):
        story = attrs.get("story", self.instance.story if self.instance else None)
        video = attrs.get("video", self.instance.video if self.instance else None)
        # Choosing one target replaces the other.
        if attrs.get("story") is not None:
            video = attrs["video"] = None
        elif attrs.get("video") is not None:
            story = attrs["story"] = None
        if (story is None) == (video is None):
            raise serializers.ValidationError("Choose either a story or a video.")
        return attrs

    def validate_story(self, story):
        if story is not None and not story.is_published:
            raise serializers.ValidationError("Only a published story can be the Daily Story.")
        return story

    def validate_video(self, video):
        if video is not None and video.story_id and not Story.objects.published().filter(pk=video.story_id).exists():
            raise serializers.ValidationError("That video's story isn't published.")
        return video


class LinkedBlogSummarySerializer(serializers.ModelSerializer):
    cover_image = serializers.SerializerMethodField()
    published_at = serializers.DateTimeField(source="created_at", read_only=True)

    def get_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.cover_image_file, None, request, size=BLOG_COVER_SIZE)

    class Meta:
        model = Blog
        fields = ["id", "slug", "title", "excerpt", "cover_image", "author_name", "published_at"]


class BlogCardExtrasMixin(serializers.Serializer):
    """The fields a blog card shows beyond the post itself: its topics, how long
    it takes to read, the first book it links to, and recent readers."""

    topics = serializers.SerializerMethodField()
    linked_story = serializers.SerializerMethodField()
    reads_30d = serializers.SerializerMethodField()

    def get_topics(self, obj):
        prefetched = getattr(obj, "_prefetched_objects_cache", {}).get("topics")
        rows = prefetched if prefetched is not None else obj.topics.all()
        return [{"name": topic.name, "slug": topic.slug} for topic in rows]

    def get_linked_story(self, obj):
        stories = getattr(obj, "published_linked_stories", None)
        if stories is None:
            stories = obj.linked_stories.published().order_by("id")[:1]
        first = next(iter(stories), None)
        return {"title": first.title, "slug": first.slug} if first else None

    def get_reads_30d(self, obj):
        # Only where the view supplies the counts (the blog list, overview).
        counts = self.context.get("reads_30d")
        return None if counts is None else counts.get(obj.pk, 0)


class BlogSerializer(BlogCardExtrasMixin, serializers.ModelSerializer):
    cover_image = serializers.SerializerMethodField()
    linked_stories = serializers.SerializerMethodField()
    linked_blogs = serializers.SerializerMethodField()
    published_at = serializers.DateTimeField(source="created_at", read_only=True)

    def get_cover_image(self, obj):
        request = self.context.get("request")
        return get_cover_image_url(obj.cover_image_file, None, request, size=BLOG_COVER_SIZE)

    def get_linked_stories(self, obj):
        stories = getattr(obj, "published_linked_stories", None)
        if stories is None:
            stories = obj.linked_stories.published().select_related("author", "story_type")
        return LinkedStorySummarySerializer(stories, many=True, context=self.context).data

    def get_linked_blogs(self, obj):
        blogs = getattr(obj, "published_linked_blogs", None)
        if blogs is None:
            blogs = obj.linked_blogs.published()
        return LinkedBlogSummarySerializer(blogs, many=True, context=self.context).data

    class Meta:
        model = Blog
        fields = [
            "id", "title", "slug", "excerpt", "content", "cover_image",
            "author_name", "linked_stories", "linked_blogs", "published_at", "updated_at",
            "topics", "reading_time_minutes", "linked_story", "reads_30d",
        ]


class BlogTopicSerializer(serializers.ModelSerializer):
    """Topics as the admin edits them (CRUD) and as the blog form lists them."""

    post_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = BlogTopic
        fields = ["id", "name", "slug", "order", "description", "post_count"]


class BlogListSerializer(BlogSerializer):
    """The blog list: a post without its body, so a page of twelve stays light."""

    class Meta(BlogSerializer.Meta):
        fields = [name for name in BlogSerializer.Meta.fields if name != "content"]


class BlogAdminSerializer(serializers.ModelSerializer):
    linked_stories = serializers.PrimaryKeyRelatedField(
        queryset=Story.objects.all(), many=True, required=False
    )
    linked_blogs = serializers.PrimaryKeyRelatedField(
        queryset=Blog.objects.all(), many=True, required=False
    )
    topics = serializers.PrimaryKeyRelatedField(queryset=BlogTopic.objects.all(), many=True, required=False)
    topic_details = serializers.SerializerMethodField(read_only=True)
    linked_story_details = serializers.SerializerMethodField(read_only=True)
    linked_blog_details = serializers.SerializerMethodField(read_only=True)
    remove_cover_image_file = serializers.BooleanField(required=False, write_only=True)
    cover_image_url = serializers.SerializerMethodField(read_only=True)
    # Copies a story's cover image onto this blog post server-side (avoids a
    # browser-side cross-origin fetch of the R2-hosted image, which R2's
    # default bucket CORS config would likely block) — see the "use this
    # story's cover" admin-panel prompt shown when linking a story.
    copy_cover_from_story = serializers.PrimaryKeyRelatedField(
        queryset=Story.objects.all(), required=False, allow_null=True, write_only=True
    )

    CLEARABLE_DATE_FIELDS = ("publish_at",)
    CLEARABLE_MANY_FIELDS = ("linked_stories", "linked_blogs", "topics")

    def to_internal_value(self, data):
        # Same multipart-empty-string-means-"clear this field" handling as
        # StoryAdminSerializer, including the Python 3.14 QueryDict.copy()
        # pickle-on-open-UploadedFile-streams workaround.
        if isinstance(data, QueryDict):
            normalized = QueryDict("", mutable=True, encoding=data.encoding)
            for key in data:
                normalized.setlist(key, list(data.getlist(key)))
            data = normalized
        elif hasattr(data, "copy"):
            data = data.copy()

        if hasattr(data, "get"):
            for field_name in self.CLEARABLE_DATE_FIELDS:
                if data.get(field_name) == "":
                    data[field_name] = None
            if hasattr(data, "getlist") and hasattr(data, "setlist"):
                for field_name in self.CLEARABLE_MANY_FIELDS:
                    if data.getlist(field_name) == [""]:
                        data.setlist(field_name, [])
        return super().to_internal_value(data)

    def get_linked_story_details(self, obj):
        return [{"id": story.id, "title": story.title, "slug": story.slug} for story in obj.linked_stories.all()]

    def get_linked_blog_details(self, obj):
        return [{"id": blog.id, "title": blog.title, "slug": blog.slug} for blog in obj.linked_blogs.all()]

    def get_topic_details(self, obj):
        return [{"id": topic.id, "name": topic.name, "slug": topic.slug} for topic in obj.topics.all()]

    def get_cover_image_url(self, obj):
        if obj.cover_image_file:
            request = self.context.get("request")
            return request.build_absolute_uri(obj.cover_image_file.url) if request else obj.cover_image_file.url
        return ""

    def _build_unique_slug(self, title: str, instance=None) -> str:
        base_slug = slugify(title) or "blog"
        slug = base_slug
        suffix = 2
        queryset = Blog.objects.all()
        if instance is not None:
            queryset = queryset.exclude(pk=instance.pk)
        while queryset.filter(slug=slug).exists():
            slug = f"{base_slug}-{suffix}"
            suffix += 1
        return slug

    def validate(self, attrs):
        title = attrs.get("title") or getattr(self.instance, "title", "")
        if not attrs.get("slug") and title:
            attrs["slug"] = self._build_unique_slug(title, self.instance)
        if self.instance and self.instance in attrs.get("linked_blogs", []):
            raise serializers.ValidationError({"linked_blogs": "A blog post cannot link to itself."})
        return attrs

    def _copy_cover_from_story(self, instance, story):
        if not story.cover_image_file:
            return
        source = story.cover_image_file
        source.open("rb")
        try:
            content = source.read()
        finally:
            source.close()
        filename = source.name.rsplit("/", 1)[-1]
        instance.cover_image_file.save(filename, ContentFile(content), save=False)

    def update(self, instance, validated_data):
        copy_cover_from_story = validated_data.pop("copy_cover_from_story", None)
        # Explicit removal/upload takes priority over a "copy from story"
        # request landing in the same payload — not reachable via the admin
        # UI today (they're presented as alternatives), but this keeps the
        # precedence unambiguous if it ever is.
        if validated_data.pop("remove_cover_image_file", False) and instance.cover_image_file:
            instance.cover_image_file.delete(save=False)
            instance.cover_image_file = None
        instance = super().update(instance, validated_data)
        if copy_cover_from_story and "cover_image_file" not in validated_data:
            self._copy_cover_from_story(instance, copy_cover_from_story)
            instance.save(update_fields=["cover_image_file"])
        return instance

    def create(self, validated_data):
        copy_cover_from_story = validated_data.pop("copy_cover_from_story", None)
        validated_data.pop("remove_cover_image_file", None)
        instance = super().create(validated_data)
        if copy_cover_from_story and "cover_image_file" not in validated_data:
            self._copy_cover_from_story(instance, copy_cover_from_story)
            instance.save(update_fields=["cover_image_file"])
        return instance

    class Meta:
        model = Blog
        fields = [
            "id", "title", "slug", "excerpt",
            "excerpt_status", "excerpt_source", "excerpt_confident", "excerpt_confidence_note", "excerpt_error",
            "content", "cover_image_file",
            "remove_cover_image_file", "copy_cover_from_story", "cover_image_url", "author_name",
            "linked_stories", "linked_story_details", "linked_blogs", "linked_blog_details",
            "topics", "topic_details",
            "topics_status", "topics_source", "topics_confident", "topics_confidence_note", "topics_error",
            "reading_time_minutes", "is_featured",
            "is_published", "publish_at",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "topics_status", "topics_source", "topics_confident", "topics_confidence_note", "topics_error",
            "reading_time_minutes",
        ]
        read_only_fields = [
            "created_at", "updated_at",
            "excerpt_status", "excerpt_source", "excerpt_confident", "excerpt_confidence_note", "excerpt_error",
        ]
        extra_kwargs = {"slug": {"required": False}}


class BlogAdminListSerializer(BlogAdminSerializer):
    """Admin blog list: omits the full HTML content body so list pages stay light."""

    class Meta(BlogAdminSerializer.Meta):
        fields = [name for name in BlogAdminSerializer.Meta.fields if name != "content"]


class AudioAdminSerializer(serializers.ModelSerializer):
    transcript_synchronized = serializers.SerializerMethodField()
    cue_count = serializers.SerializerMethodField()

    def get_transcript_synchronized(self, obj):
        return _resolve_transcript_synchronized(obj)

    def get_cue_count(self, obj):
        cached = getattr(obj, "_cue_count", None)
        return cached if cached is not None else obj.transcript_cues.count()

    def _build_unique_slug(self, story, title: str, instance=None) -> str:
        base_slug = slugify(title) or "audio"
        slug = base_slug
        suffix = 2
        queryset = Audio.objects.filter(story=story)
        if instance is not None:
            queryset = queryset.exclude(pk=instance.pk)
        while queryset.filter(slug=slug).exists():
            slug = f"{base_slug}-{suffix}"
            suffix += 1
        return slug

    def validate(self, attrs):
        story = attrs.get("story") or getattr(self.instance, "story", None)
        title = attrs.get("title") or getattr(self.instance, "title", "")
        slug = attrs.get("slug")

        if title and (slug is None or str(slug).strip() == ""):
            attrs["slug"] = self._build_unique_slug(story, title, self.instance)
        return attrs

    def validate_audio_file(self, value):
        # Re-encodes on the way in if the source uses a legacy sample rate
        # some browsers can't decode — see audio_processing.py.
        return normalize_uploaded_audio(value) if value else value

    def _probe_duration_from_upload(self, uploaded_file):
        # Probes the file that's about to be saved, not the one that was just
        # saved — reading it back from instance.audio_file after super().create()/
        # update() would mean a live network round-trip to remote storage (see
        # reading_time.probe_audio_duration_seconds). The upload is already
        # sitting in memory/local temp storage right here, pre-save.
        raw_bytes = reading_time.read_local_upload_bytes(uploaded_file)
        if raw_bytes is None:
            return None
        return reading_time.probe_audio_duration_from_bytes(raw_bytes)

    def create(self, validated_data):
        audio_file = validated_data.get("audio_file")
        validated_data["file_size_bytes"] = getattr(audio_file, "size", 0) or 0
        duration = self._probe_duration_from_upload(audio_file)
        instance = super().create(validated_data)
        if duration is not None:
            instance.duration_seconds = duration
            instance.save(update_fields=["duration_seconds"])
        return instance

    def update(self, instance, validated_data):
        audio_file = validated_data.get("audio_file")
        duration = None
        if audio_file is not None:
            validated_data["file_size_bytes"] = getattr(audio_file, "size", 0) or 0
            duration = self._probe_duration_from_upload(audio_file)
        instance = super().update(instance, validated_data)
        if "audio_file" in validated_data and duration is not None:
            instance.duration_seconds = duration
            instance.save(update_fields=["duration_seconds"])
        return instance

    class Meta:
        model = Audio
        fields = [
            "id",
            "story",
            "title",
            "slug",
            "audio_file",
            "transcript",
            "transcript_synchronized",
            "cue_count",
            "order",
            "duration_seconds",
            "file_size_bytes",
            "read_along_offset_ms",
        ]
        read_only_fields = [
            "transcript_synchronized",
            "cue_count",
            "duration_seconds",
            "file_size_bytes",
        ]


class FlexibleDurationField(serializers.Field):
    """Reads back a float of seconds; accepts either a number of seconds or a
    "mm:ss" / "hh:mm:ss" string on write."""

    def to_representation(self, value):
        return value

    def to_internal_value(self, data):
        if data in (None, ""):
            return None
        seconds = parse_duration_seconds(data)
        if seconds is None or seconds < 0:
            raise serializers.ValidationError("Enter a duration in seconds or mm:ss.")
        return seconds


class VideoAdminSerializer(serializers.ModelSerializer):
    # Accepts a URL or bare id on write; the parsed 11-char id is returned.
    youtube_url = serializers.CharField()
    duration_seconds = FlexibleDurationField(required=False, allow_null=True)
    remove_cover_image_file = serializers.BooleanField(required=False, write_only=True)
    cover_image_url = serializers.SerializerMethodField(read_only=True)
    story_detail = serializers.SerializerMethodField(read_only=True)
    video_type_detail = serializers.SerializerMethodField(read_only=True)
    series_detail = VideoSeriesSerializer(source="series", read_only=True)

    def get_video_type_detail(self, obj):
        if obj.video_type is None:
            return None
        return {"id": obj.video_type.id, "name": obj.video_type.name}

    def get_cover_image_url(self, obj):
        if obj.cover_image_file:
            request = self.context.get("request")
            return request.build_absolute_uri(obj.cover_image_file.url) if request else obj.cover_image_file.url
        return ""

    def get_story_detail(self, obj):
        if obj.story is None:
            return None
        return {"id": obj.story.id, "title": obj.story.title, "slug": obj.story.slug}

    def update(self, instance, validated_data):
        if validated_data.pop("remove_cover_image_file", False) and instance.cover_image_file:
            instance.cover_image_file.delete(save=False)
            instance.cover_image_file = None
        return super().update(instance, validated_data)

    def create(self, validated_data):
        validated_data.pop("remove_cover_image_file", None)
        return super().create(validated_data)

    def _build_unique_slug(self, story, title: str, instance=None) -> str:
        base_slug = slugify(title) or "video"
        slug = base_slug
        suffix = 2
        queryset = Video.objects.filter(story=story)
        if instance is not None:
            queryset = queryset.exclude(pk=instance.pk)
        while queryset.filter(slug=slug).exists():
            slug = f"{base_slug}-{suffix}"
            suffix += 1
        return slug

    def to_internal_value(self, data):
        attrs = super().to_internal_value(data)
        # The Videos admin page doesn't ask for an order — append to the end
        # of the story's list when a video is created for (or moved to) a
        # story. Done here rather than in validate() so it happens before the
        # (story, order) UniqueTogetherValidator would reject the default of 1.
        story = attrs.get("story") or getattr(self.instance, "story", None)
        story_changed = self.instance is None or (
            "story" in attrs and attrs["story"] != self.instance.story
        )
        # Checks `data`, not `attrs`: DRF fills in the model default (1) for
        # unique_together fields, so "order" is always in attrs.
        order_sent = hasattr(data, "get") and data.get("order") not in (None, "")
        if story and not order_sent and story_changed:
            last_order = Video.objects.filter(story=story).aggregate(m=Max("order"))["m"] or 0
            attrs["order"] = last_order + 1
        return attrs

    def validate_youtube_url(self, value):
        video_id = parse_youtube_id(value)
        if not video_id:
            raise serializers.ValidationError(
                "Enter a valid YouTube video URL or id."
            )
        self._parsed_youtube_id = video_id
        return value.strip()

    def validate(self, attrs):
        story = attrs.get("story") or getattr(self.instance, "story", None)
        title = attrs.get("title") or getattr(self.instance, "title", "")
        slug = attrs.get("slug")

        if title and (slug is None or str(slug).strip() == ""):
            attrs["slug"] = self._build_unique_slug(story, title, self.instance)

        parsed_id = getattr(self, "_parsed_youtube_id", None)
        if parsed_id:
            attrs["youtube_id"] = parsed_id
        return attrs

    class Meta:
        model = Video
        fields = [
            "id",
            "story",
            "video_type",
            "video_type_detail",
            "series",
            "series_detail",
            "title",
            "display_title",
            "slug",
            "youtube_url",
            "youtube_id",
            "order",
            "duration_seconds",
            "aspect_ratio",
            "cover_image_file",
            "remove_cover_image_file",
            "cover_image_url",
            "story_detail",
            "featured_rank",
            "created_at",
        ]
        read_only_fields = ["youtube_id", "created_at"]


class SubmissionAdminSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)
    story_type = serializers.CharField(source="story_type.name", read_only=True)
    genres = GenreSerializer(many=True, read_only=True)
    cover_image = serializers.SerializerMethodField()
    cover_image_url = serializers.SerializerMethodField()
    pdf_file_url = serializers.SerializerMethodField()
    epub_file_url = serializers.SerializerMethodField()

    class Meta:
        model = Submission
        fields = [
            "id",
            "user",
            "user_email",
            "title",
            "about",
            "content",
            "story_type",
            "language",
            "genres",
            "cover_image",
            "cover_image_url",
            "notes",
            "pdf_file",
            "pdf_file_url",
            "epub_file",
            "epub_file_url",
            "status",
            "reviewer_notes",
            "published_story",
            "reviewed_by",
            "reviewed_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "user",
            "user_email",
            "title",
            "about",
            "content",
            "story_type",
            "language",
            "genres",
            "cover_image",
            "cover_image_url",
            "notes",
            "pdf_file",
            "pdf_file_url",
            "epub_file",
            "epub_file_url",
            "published_story",
            "reviewed_by",
            "reviewed_at",
            "created_at",
            "updated_at",
        ]

    def get_cover_image(self, obj):
        if obj.cover_image_file:
            request = self.context.get("request")
            return request.build_absolute_uri(obj.cover_image_file.url) if request else obj.cover_image_file.url
        return obj.cover_image or ""

    def get_cover_image_url(self, obj):
        return self.get_cover_image(obj)

    def get_pdf_file_url(self, obj):
        if not obj.pdf_file:
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(obj.pdf_file.url) if request else obj.pdf_file.url

    def get_epub_file_url(self, obj):
        if not obj.epub_file:
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(obj.epub_file.url) if request else obj.epub_file.url


class StoryQueueSerializer(serializers.ModelSerializer):
    story_type = serializers.PrimaryKeyRelatedField(
        queryset=StoryType.objects.all(), required=False, allow_null=True
    )
    genres = serializers.PrimaryKeyRelatedField(queryset=Genre.objects.all(), many=True, required=False)
    categories = serializers.PrimaryKeyRelatedField(queryset=Category.objects.all(), many=True, required=False)
    tags = serializers.PrimaryKeyRelatedField(queryset=Tag.objects.all(), many=True, required=False)
    themes = serializers.PrimaryKeyRelatedField(queryset=Theme.objects.all(), many=True, required=False)
    published_date_label = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = StoryQueue
        fields = [
            "id",
            "title",
            "author_name",
            "about",
            "content",
            "notes",
            "story_type",
            "country",
            "language",
            "genres",
            "categories",
            "tags",
            "themes",
            "original_published_year",
            "original_published_month",
            "original_published_day",
            "published_date_label",
            "epub_link",
            "pdf_link",
            "cover_image_link",
            "is_added",
            "added_story",
            "created_at",
        ]
        read_only_fields = ["is_added", "added_story", "created_at"]

    def get_published_date_label(self, obj):
        return obj.published_date_display()

    def validate(self, attrs):
        # Same "only meaningful in combination" rule as StoryAdminSerializer
        # — a day without a month, or a month without a year, can't be
        # formatted into anything sensible.
        year = attrs.get("original_published_year", getattr(self.instance, "original_published_year", None))
        month = attrs.get("original_published_month", getattr(self.instance, "original_published_month", None))
        day = attrs.get("original_published_day", getattr(self.instance, "original_published_day", None))
        if month and not year:
            raise serializers.ValidationError({"original_published_month": "Requires the year to also be set."})
        if day and not month:
            raise serializers.ValidationError({"original_published_day": "Requires the month to also be set."})
        if year and month and day:
            try:
                date(year, month, day)
            except ValueError:
                raise serializers.ValidationError({"original_published_day": "Not a valid date."})
        return attrs


class BlogCardSerializer(BlogCardExtrasMixin, serializers.ModelSerializer):
    """Just what a blog card shows — no body text, so homepage sections stay
    light."""

    cover_image = serializers.SerializerMethodField()
    published_at = serializers.DateTimeField(source="created_at", read_only=True)

    def get_cover_image(self, obj):
        return get_cover_image_url(obj.cover_image_file, None, self.context.get("request"), size=BLOG_COVER_SIZE)

    class Meta:
        model = Blog
        fields = [
            "id", "title", "slug", "excerpt", "cover_image", "author_name", "published_at", "updated_at",
            "topics", "reading_time_minutes", "linked_story", "reads_30d",
        ]


class HomeSectionAdminSerializer(serializers.ModelSerializer):
    stories_detail = serializers.SerializerMethodField()

    def get_stories_detail(self, obj):
        ids = (obj.config or {}).get("story_ids") or []
        if obj.section_type != HomeSection.TYPE_STORIES_MANUAL or not ids:
            return []
        titles = dict(Story.objects.filter(pk__in=ids).values_list("pk", "title"))
        return [{"id": i, "title": titles[i]} for i in ids if i in titles]

    def validate_icon(self, value):
        if value and value not in HOME_SECTION_ICON_NAMES:
            raise serializers.ValidationError("Unknown icon.")
        return value

    def validate_see_all_url(self, value):
        value = value.strip()
        if value and not (value.startswith("/") or value.startswith("https://") or value.startswith("http://")):
            raise serializers.ValidationError("Use a site path like /library or a full https:// URL.")
        return value

    def validate_anchor_id(self, value):
        import re
        from .home_sections import RESERVED_ANCHOR_IDS

        value = (value or "").strip()
        if not value:
            return ""
        if not re.match(r"^[a-z][a-z0-9-]{0,39}$", value):
            raise serializers.ValidationError(
                "Use lowercase letters, numbers, and hyphens, starting with a letter (max 40 characters)."
            )
        if value in RESERVED_ANCHOR_IDS:
            raise serializers.ValidationError(f'"{value}" is a reserved anchor id.')
        qs = HomeSection.objects.filter(anchor_id__iexact=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Another homepage section already uses this anchor id.")
        return value

    def validate_display(self, value):
        from .home_sections import clean_display

        try:
            return clean_display(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))

    def to_representation(self, instance):
        from .home_sections import DEFAULT_DISPLAY, clean_display

        data = super().to_representation(instance)
        try:
            data["display"] = clean_display(instance.display)
        except ValueError:
            data["display"] = dict(DEFAULT_DISPLAY)
        return data

    def validate(self, attrs):
        from .home_sections import CARD_STYLE_OPTIONS, LAYOUT_OPTIONS, TYPE_META, clean_config

        section_type = attrs.get("section_type") or (self.instance.section_type if self.instance else None)
        if "config" in attrs or "section_type" in attrs:
            raw = attrs.get("config", self.instance.config if self.instance else {})
            try:
                attrs["config"] = clean_config(section_type, raw)
            except ValueError as exc:
                raise serializers.ValidationError({"config": str(exc)})
        if section_type == HomeSection.TYPE_STORIES_MANUAL and "config" in attrs:
            ids = attrs["config"].get("story_ids", [])
            found = set(Story.objects.filter(pk__in=ids).values_list("pk", flat=True))
            if found != set(ids):
                raise serializers.ValidationError({"config": "Some picked stories no longer exist."})
        if section_type in HomeSection.CONTENT_TYPES:
            meta = TYPE_META.get(section_type, {})
            allowed_layouts = meta.get("layouts", [])
            allowed_styles = meta.get("card_styles", [])
            layout_changed = "layout" in attrs and (
                self.instance is None or attrs["layout"] != self.instance.layout
            )
            if layout_changed and attrs["layout"] not in allowed_layouts:
                label = LAYOUT_OPTIONS.get(attrs["layout"], {}).get("label", attrs["layout"])
                raise serializers.ValidationError(
                    {"layout": f"{label} is only available for story sections."}
                )
            style_changed = "card_style" in attrs and (
                self.instance is None or attrs["card_style"] != self.instance.card_style
            )
            if style_changed and attrs["card_style"] not in allowed_styles:
                label = CARD_STYLE_OPTIONS.get(attrs["card_style"], {}).get("label", attrs["card_style"])
                raise serializers.ValidationError(
                    {"card_style": f"{label} is only available for story sections."}
                )
        title = attrs.get("title", self.instance.title if self.instance else "")
        if section_type in (
            HomeSection.CONTENT_TYPES | {HomeSection.TYPE_BANNER, HomeSection.TYPE_NEW_ENTRIES}
        ) and not (title or "").strip():
            raise serializers.ValidationError({"title": "A title is required for this section type."})
        starts_at = attrs.get("starts_at", self.instance.starts_at if self.instance else None)
        ends_at = attrs.get("ends_at", self.instance.ends_at if self.instance else None)
        if starts_at and ends_at and ends_at <= starts_at:
            raise serializers.ValidationError({"ends_at": "The end must be after the start."})
        return attrs

    class Meta:
        model = HomeSection
        fields = [
            "id", "title", "subtitle", "section_type", "variant", "position", "is_enabled", "icon",
            "layout", "columns_mobile", "columns_desktop", "card_style", "item_limit", "allow_repeats",
            "show_see_all", "see_all_label", "see_all_url", "config", "stories_detail", "updated_at",
            "show_to", "starts_at", "ends_at", "device", "anchor_id", "display",
        ]
        read_only_fields = ["updated_at"]
        extra_kwargs = {"position": {"required": False}}


def _audiobook_status(obj) -> str:
    if not obj.is_published:
        return "draft"
    if obj.publish_at and obj.publish_at > timezone.now():
        return "scheduled"
    return "published"


def _unique_audiobook_series_slug(name: str, instance=None) -> str:
    base = (slugify(name) or "series")[:130]
    slug = base
    suffix = 2
    qs = AudiobookSeries.objects.all()
    if instance is not None:
        qs = qs.exclude(pk=instance.pk)
    while qs.filter(slug=slug).exists():
        slug = f"{base}-{suffix}"[:140]
        suffix += 1
    return slug


def _unique_audiobook_slug_for_admin(base_text: str, instance=None) -> str:
    base = (slugify(base_text) or "audiobook")[:240]
    slug = base
    suffix = 2
    qs = Audiobook.objects.all()
    if instance is not None:
        qs = qs.exclude(pk=instance.pk)
    while qs.filter(slug=slug).exists():
        slug = f"{base}-{suffix}"[:256]
        suffix += 1
    return slug


class AudiobookSeriesAdminSerializer(serializers.ModelSerializer):
    title = serializers.CharField(source="name", max_length=120)
    slug = serializers.SlugField(max_length=140, required=False, allow_blank=True)
    audiobook_count = serializers.SerializerMethodField(read_only=True)

    def get_audiobook_count(self, obj):
        annotated = getattr(obj, "_audiobook_count", None)
        if annotated is not None:
            return annotated
        return obj.items.count()

    def validate_title(self, value):
        cleaned = (value or "").strip()
        if not cleaned:
            raise serializers.ValidationError("Title is required.")
        qs = AudiobookSeries.objects.filter(name__iexact=cleaned)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A series with this title already exists.")
        return cleaned

    def validate(self, attrs):
        name = attrs.get("name") or (self.instance.name if self.instance else "")
        raw_slug = attrs.get("slug")
        if raw_slug is None and self.instance is None:
            attrs["slug"] = _unique_audiobook_series_slug(name)
        elif raw_slug is not None:
            cleaned_slug = raw_slug.strip()
            if not cleaned_slug:
                attrs["slug"] = _unique_audiobook_series_slug(name, self.instance)
            else:
                qs = AudiobookSeries.objects.filter(slug=cleaned_slug)
                if self.instance is not None:
                    qs = qs.exclude(pk=self.instance.pk)
                if qs.exists():
                    raise serializers.ValidationError({"slug": "A series with this slug already exists."})
                attrs["slug"] = cleaned_slug
        return attrs

    class Meta:
        model = AudiobookSeries
        fields = ["id", "title", "slug", "description", "audiobook_count"]


class AudiobookSeriesAdminDetailSerializer(AudiobookSeriesAdminSerializer):
    audiobooks = serializers.SerializerMethodField(read_only=True)

    def get_audiobooks(self, obj):
        request = self.context.get("request")
        cache = getattr(obj, "_prefetched_objects_cache", None)
        items = (
            list(cache["items"])
            if cache and "items" in cache
            else list(
                obj.items.select_related(
                    "audiobook",
                    "audiobook__author",
                    "audiobook__story",
                    "audiobook__story__author",
                ).order_by("order", "audiobook__title")
            )
        )
        rows = []
        for item in items:
            ab = item.audiobook
            author = ab.effective_author()
            rows.append(
                {
                    "id": ab.id,
                    "title": ab.effective_title() or ab.title,
                    "slug": ab.slug,
                    "cover": ab.effective_cover(request, size=AUDIOBOOK_COVER_SIZE),
                    "author_name": author.name if author else "",
                    "narrator": ab.narrator,
                    "order": item.order,
                    "track_count": ab.track_count,
                    "total_duration_seconds": ab.total_duration_seconds,
                    "status": _audiobook_status(ab),
                }
            )
        return rows

    class Meta(AudiobookSeriesAdminSerializer.Meta):
        fields = AudiobookSeriesAdminSerializer.Meta.fields + ["audiobooks"]


class AudiobookTrackAdminSerializer(serializers.ModelSerializer):
    audio_file = serializers.FileField(required=False)
    audio_file_name = serializers.SerializerMethodField(read_only=True)
    has_transcript = serializers.SerializerMethodField(read_only=True)
    has_cues = serializers.SerializerMethodField(read_only=True)
    cue_count = serializers.SerializerMethodField(read_only=True)
    transcript_state = serializers.SerializerMethodField(read_only=True)

    def get_audio_file_name(self, obj):
        import os

        if not obj.audio_file:
            return ""
        return os.path.basename(obj.audio_file.name or "")

    def get_has_transcript(self, obj):
        return bool(rich_text_has_content(obj.transcript))

    def get_has_cues(self, obj):
        annotated = getattr(obj, "_has_timed_cues", None)
        if annotated is not None:
            return bool(annotated)
        return obj.transcript_cues.exists()

    def get_cue_count(self, obj):
        annotated = getattr(obj, "_cue_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.transcript_cues.count()

    def get_transcript_state(self, obj):
        if self.get_has_cues(obj):
            return "synced"
        if self.get_has_transcript(obj):
            return "plain"
        return "empty"

    def validate_audio_file(self, value):
        if value is None:
            return value
        return normalize_uploaded_audio(value)

    def validate_title(self, value):
        cleaned = (value or "").strip()
        if not cleaned:
            raise serializers.ValidationError("Track title cannot be blank.")
        return cleaned

    def update(self, instance, validated_data):
        uploaded_file = validated_data.get("audio_file")
        if uploaded_file is not None:
            raw_bytes = reading_time.read_local_upload_bytes(uploaded_file)
            validated_data["duration_seconds"] = reading_time.probe_audio_duration_from_bytes(raw_bytes)
            validated_data["file_size_bytes"] = len(raw_bytes) if raw_bytes else (getattr(uploaded_file, "size", 0) or 0)
        if "title" in validated_data and not instance.slug:
            validated_data["slug"] = slugify(validated_data["title"])[:256] or f"track-{instance.pk}"
        return super().update(instance, validated_data)

    class Meta:
        model = Audio
        fields = [
            "id",
            "title",
            "slug",
            "order",
            "audio_file",
            "audio_file_name",
            "duration_seconds",
            "file_size_bytes",
            "has_transcript",
            "has_cues",
            "cue_count",
            "transcript_state",
            "read_along_offset_ms",
        ]
        read_only_fields = [
            "slug",
            "duration_seconds",
            "file_size_bytes",
            "has_transcript",
            "has_cues",
            "cue_count",
            "transcript_state",
        ]


def _serialize_admin_series_items(obj):
    cache = getattr(obj, "_prefetched_objects_cache", None)
    items = (
        list(cache["series_items"])
        if cache and "series_items" in cache
        else list(obj.series_items.select_related("series").order_by("order", "series__name"))
    )
    return [
        {
            "id": item.series_id,
            "title": item.series.name,
            "slug": item.series.slug,
            "order": item.order,
        }
        for item in items
    ]


class AudiobookAdminListSerializer(serializers.ModelSerializer):
    effective_title = serializers.SerializerMethodField()
    cover = serializers.SerializerMethodField()
    author_name = serializers.SerializerMethodField()
    story = serializers.SerializerMethodField()
    is_standalone = serializers.SerializerMethodField()
    series = serializers.SerializerMethodField()
    series_count = serializers.SerializerMethodField()
    track_count = serializers.SerializerMethodField()
    total_duration_seconds = serializers.SerializerMethodField()
    missing_duration_count = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()

    def get_effective_title(self, obj):
        return obj.effective_title()

    def get_cover(self, obj):
        return obj.effective_cover(self.context.get("request"), size=AUDIOBOOK_COVER_SIZE)

    def get_author_name(self, obj):
        author = obj.effective_author()
        return author.name if author else ""

    def get_story(self, obj):
        if not obj.story_id:
            return None
        return {"id": obj.story.id, "title": obj.story.title, "slug": obj.story.slug}

    def get_is_standalone(self, obj):
        return obj.story_id is None

    def get_series(self, obj):
        return _serialize_admin_series_items(obj)

    def get_series_count(self, obj):
        cache = getattr(obj, "_prefetched_objects_cache", None)
        if cache and "series_items" in cache:
            return len(cache["series_items"])
        return obj.series_items.count()

    def get_track_count(self, obj):
        annotated = getattr(obj, "_track_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.track_count

    def get_total_duration_seconds(self, obj):
        annotated = getattr(obj, "_total_duration_seconds", None)
        if annotated is not None:
            return float(annotated)
        return obj.total_duration_seconds

    def get_missing_duration_count(self, obj):
        annotated = getattr(obj, "_missing_duration_count", None)
        if annotated is not None:
            return int(annotated)
        return (
            obj.tracks.filter(audio_file__isnull=False)
            .exclude(audio_file="")
            .filter(Q(duration_seconds__isnull=True) | Q(duration_seconds__lte=0))
            .count()
        )

    def get_status(self, obj):
        return _audiobook_status(obj)

    class Meta:
        model = Audiobook
        fields = [
            "id",
            "title",
            "display_title",
            "effective_title",
            "slug",
            "cover",
            "author_name",
            "narrator",
            "story",
            "is_standalone",
            "series",
            "series_count",
            "track_count",
            "total_duration_seconds",
            "missing_duration_count",
            "is_published",
            "publish_at",
            "status",
            "updated_at",
        ]


class AudiobookAdminDetailSerializer(serializers.ModelSerializer):
    title = serializers.CharField(max_length=256, required=False, allow_blank=True)
    slug = serializers.SlugField(max_length=256, required=False, allow_blank=True)
    story = serializers.PrimaryKeyRelatedField(queryset=Story.objects.all(), required=False, allow_null=True)
    author = serializers.PrimaryKeyRelatedField(queryset=Author.objects.all(), required=False, allow_null=True)
    genres = serializers.PrimaryKeyRelatedField(queryset=Genre.objects.all(), many=True, required=False)
    cover_image_file = serializers.ImageField(required=False, allow_null=True)
    remove_cover = serializers.BooleanField(write_only=True, required=False, default=False)
    series_items = serializers.JSONField(write_only=True, required=False)

    effective_title = serializers.SerializerMethodField(read_only=True)
    cover = serializers.SerializerMethodField(read_only=True)
    own_cover = serializers.SerializerMethodField(read_only=True)
    author_name = serializers.SerializerMethodField(read_only=True)
    story_detail = serializers.SerializerMethodField(read_only=True)
    series = serializers.SerializerMethodField(read_only=True)
    series_count = serializers.SerializerMethodField(read_only=True)
    is_standalone = serializers.SerializerMethodField(read_only=True)
    track_count = serializers.SerializerMethodField(read_only=True)
    total_duration_seconds = serializers.SerializerMethodField(read_only=True)
    missing_duration_count = serializers.SerializerMethodField(read_only=True)
    status = serializers.SerializerMethodField(read_only=True)
    effective = serializers.SerializerMethodField(read_only=True)
    tracks = serializers.SerializerMethodField(read_only=True)

    def get_effective_title(self, obj):
        return obj.effective_title()

    def get_cover(self, obj):
        return obj.effective_cover(self.context.get("request"), size=AUDIOBOOK_COVER_SIZE)

    def get_own_cover(self, obj):
        return get_cover_image_url(obj.cover_image_file, None, self.context.get("request"), size=AUDIOBOOK_COVER_SIZE)

    def get_author_name(self, obj):
        author = obj.effective_author()
        return author.name if author else ""

    def get_story_detail(self, obj):
        if not obj.story_id:
            return None
        return {"id": obj.story.id, "title": obj.story.title, "slug": obj.story.slug}

    def get_series(self, obj):
        return _serialize_admin_series_items(obj)

    def get_series_count(self, obj):
        cache = getattr(obj, "_prefetched_objects_cache", None)
        if cache and "series_items" in cache:
            return len(cache["series_items"])
        return obj.series_items.count()

    def validate_series_items(self, value):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (ValueError, TypeError):
                raise serializers.ValidationError("series_items must be valid JSON.")
        if not isinstance(value, list):
            raise serializers.ValidationError("series_items must be a list.")
        cleaned = []
        seen_ids = set()
        for entry in value:
            if not isinstance(entry, dict):
                raise serializers.ValidationError("Each item must be an object with series_id.")
            raw_sid = entry.get("series_id")
            if not isinstance(raw_sid, int) or isinstance(raw_sid, bool) or raw_sid <= 0:
                raise serializers.ValidationError("Each item requires a positive integer series_id.")
            if raw_sid in seen_ids:
                raise serializers.ValidationError("Duplicate series_id values are not allowed.")
            seen_ids.add(raw_sid)
            raw_order = entry.get("order")
            if raw_order is not None:
                if not isinstance(raw_order, int) or isinstance(raw_order, bool) or raw_order < 0:
                    raise serializers.ValidationError("order must be a non-negative integer or null.")
            cleaned.append({"series_id": raw_sid, "order": raw_order})

        if seen_ids:
            existing_ids = set(
                AudiobookSeries.objects.filter(pk__in=seen_ids).values_list("pk", flat=True)
            )
            missing = seen_ids - existing_ids
            if missing:
                raise serializers.ValidationError(f"Unknown series_id(s): {sorted(missing)}")
        return cleaned

    def _sync_series_items(self, instance, items_payload):
        from django.db import transaction

        with transaction.atomic():
            existing_by_sid = {
                item.series_id: item for item in AudiobookSeriesItem.objects.filter(audiobook=instance)
            }
            target_sids = {entry["series_id"] for entry in items_payload}
            removed_sids = set(existing_by_sid.keys()) - target_sids
            if removed_sids:
                AudiobookSeriesItem.objects.filter(
                    audiobook=instance, series_id__in=removed_sids
                ).delete()

            for entry in items_payload:
                sid = entry["series_id"]
                req_order = entry["order"]
                if sid in existing_by_sid:
                    if req_order is not None and existing_by_sid[sid].order != req_order:
                        existing_by_sid[sid].order = req_order
                        existing_by_sid[sid].save(update_fields=["order"])
                else:
                    if req_order is None:
                        max_ord = (
                            AudiobookSeriesItem.objects.filter(series_id=sid)
                            .aggregate(m=Max("order"))
                            .get("m")
                            or 0
                        )
                        req_order = max_ord + 1
                    AudiobookSeriesItem.objects.create(
                        audiobook=instance, series_id=sid, order=req_order
                    )
            # Clear stale prefetch cache so response reflects updated memberships
            if hasattr(instance, "_prefetched_objects_cache"):
                instance._prefetched_objects_cache.pop("series_items", None)

    def get_is_standalone(self, obj):
        return obj.story_id is None

    def get_track_count(self, obj):
        annotated = getattr(obj, "_track_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.track_count

    def get_total_duration_seconds(self, obj):
        annotated = getattr(obj, "_total_duration_seconds", None)
        if annotated is not None:
            return float(annotated)
        return obj.total_duration_seconds

    def get_missing_duration_count(self, obj):
        annotated = getattr(obj, "_missing_duration_count", None)
        if annotated is not None:
            return int(annotated)
        return (
            obj.tracks.filter(audio_file__isnull=False)
            .exclude(audio_file="")
            .filter(Q(duration_seconds__isnull=True) | Q(duration_seconds__lte=0))
            .count()
        )

    def get_status(self, obj):
        return _audiobook_status(obj)

    def get_effective(self, obj):
        author = obj.effective_author()
        genres = obj.effective_genres()
        return {
            "title": obj.effective_title(),
            "author": {"id": author.id, "name": author.name} if author else None,
            "author_name": author.name if author else "",
            "language": obj.effective_language(),
            "about": obj.effective_about(),
            "genres": [{"id": g.id, "name": g.name} for g in genres],
            "cover": obj.effective_cover(self.context.get("request"), size=AUDIOBOOK_COVER_SIZE),
        }

    def get_tracks(self, obj):
        tracks = obj.tracks.all().order_by("order", "id")
        return AudiobookTrackAdminSerializer(tracks, many=True, context=self.context).data

    def validate(self, attrs):
        story = attrs.get("story", getattr(self.instance, "story", None))
        title = attrs.get("title", getattr(self.instance, "title", ""))
        title = (title or "").strip()

        errors = {}

        if not title:
            if story is not None:
                title = story.title
            else:
                errors["title"] = "Title is required for standalone audiobooks."
        attrs["title"] = title

        if story is None:
            author = attrs.get("author", getattr(self.instance, "author", None))
            language = (attrs.get("language", getattr(self.instance, "language", "")) or "").strip()
            about = (attrs.get("about", getattr(self.instance, "about", "")) or "").strip()
            if author is None:
                errors["author"] = "Author is required when not linked to a story."
            if not language:
                errors["language"] = "Language is required when not linked to a story."
            if not about:
                errors["about"] = "About is required when not linked to a story."

        raw_slug = attrs.get("slug")
        if raw_slug is None and self.instance is None:
            seed = title or (story.slug if story is not None else "audiobook")
            attrs["slug"] = _unique_audiobook_slug_for_admin(seed)
        elif raw_slug is not None:
            cleaned_slug = raw_slug.strip()
            if not cleaned_slug:
                seed = title or (story.slug if story is not None else "audiobook")
                attrs["slug"] = _unique_audiobook_slug_for_admin(seed, self.instance)
            else:
                qs = Audiobook.objects.filter(slug=cleaned_slug)
                if self.instance is not None:
                    qs = qs.exclude(pk=self.instance.pk)
                if qs.exists():
                    errors["slug"] = "An audiobook with this slug already exists."
                else:
                    attrs["slug"] = cleaned_slug

        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def create(self, validated_data):
        validated_data.pop("remove_cover", False)
        genres = validated_data.pop("genres", None)
        series_items = validated_data.pop("series_items", None)
        instance = super().create(validated_data)
        if genres is not None:
            instance.genres.set(genres)
        if series_items is not None:
            self._sync_series_items(instance, series_items)
        return instance

    def update(self, instance, validated_data):
        remove_cover = validated_data.pop("remove_cover", False)
        genres = validated_data.pop("genres", None)
        series_items = validated_data.pop("series_items", None)
        if remove_cover and "cover_image_file" not in validated_data:
            if instance.cover_image_file:
                instance.cover_image_file.delete(save=False)
            instance.cover_image_file = None
        instance = super().update(instance, validated_data)
        if genres is not None:
            instance.genres.set(genres)
        if series_items is not None:
            self._sync_series_items(instance, series_items)
        return instance

    class Meta:
        model = Audiobook
        fields = [
            "id",
            "title",
            "display_title",
            "effective_title",
            "slug",
            "story",
            "story_detail",
            "is_standalone",
            "author",
            "author_name",
            "narrator",
            "language",
            "about",
            "genres",
            "series",
            "series_count",
            "series_items",
            "cover_image_file",
            "remove_cover",
            "own_cover",
            "cover",
            "is_published",
            "publish_at",
            "status",
            "track_count",
            "total_duration_seconds",
            "missing_duration_count",
            "effective",
            "tracks",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]
