// lib/services/prompt_stream.dart
import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';

import 'api_service.dart';

/// One guided-recall card ("I still can't find it"). See the server's
/// api/recall_cards.py for the order and wording.
class RecallCard {
  const RecallCard({
    required this.kind,
    required this.question,
    this.hint = '',
    this.showImage = false,
    this.audioId,
  });

  /// companion / context / after / doorway / busy / habit / rest
  final String kind;
  final String question;
  final String hint;

  /// Show the last-seen picture on this card
  final bool showImage;

  /// The card's spoken audio (see CardAudio), or null
  final String? audioId;

  factory RecallCard.fromJson(Map<String, dynamic> json) => RecallCard(
        kind: json['kind']?.toString() ?? '',
        question: json['question']?.toString() ?? '',
        hint: json['hint']?.toString() ?? '',
        showImage: json['show_image'] == true,
        audioId: json['audio_id']?.toString(),
      );
}

/// Holds everything the server streams back for ONE question.
/// Screens listen to it, so each piece (image -> text -> audio)
/// shows up the moment it arrives.
class PromptResult extends ChangeNotifier {
  String intent = '';
  String? status;
  String? registeredName;
  String? seenAt;

  /// Kind of object asked about, e.g. "backpack".
  String? className;

  /// True when a DIFFERENT object of the same class is visible right now
  /// (e.g. "last_seen" answer while another backpack is on the CCTV).
  bool otherLive = false;

  /// Number of images the server will send (0 = text only).
  /// Null until the "meta" event arrives.
  int? imageCount;

  /// False when the server said no voice reply is coming (typed small
  /// talk is answered with text only). True until told otherwise.
  bool audioExpected = true;

  /// The question is small talk with the AI (not finding an object).
  bool get isTalk => intent.toLowerCase() == 'talk_ai';

  bool get hasText => text.trim().isNotEmpty;
  bool get hasImage => imageBase64 != null && imageBase64!.isNotEmpty;
  bool get hasAudio => audioBase64 != null && audioBase64!.isNotEmpty;

  /// The user's registered object is visible right now.
  bool get isLive => status == 'live in cctv' || status == 'live in camera';

  /// The user's registered object is not visible; image = where it was.
  bool get isLastSeen => status == 'last_seen';

  /// The user's object was NOT found; the image shows a different object
  /// of the same class (seen live or before). It must not be presented
  /// as the user's object.
  bool get isDifferentObject =>
      status == 'different_object_live' || status == 'different_object_seen';

  /// False once the server said no image is coming.
  bool get expectsImage => imageCount == null || imageCount! > 0;

  // ---- Guided recall ("I still can't find it") ----

  /// Swipeable recall cards, in order. Empty unless the "cards" event came.
  List<RecallCard> recallCards = const [];

  /// The object the cards are about, e.g. "wallet".
  String? recallObjectName;

  /// Last-seen picture for the cards (base64 JPEG), or null.
  String? recallImageBase64;

  /// e.g. "December 02, 2026 at 03:42 PM", or null if never seen.
  String? recallSeenAtText;

  bool get hasCards => recallCards.isNotEmpty;

  String text = '';
  String? imageBase64;
  String? imageType;
  String? audioBase64;
  String? audioType;

  String? error;
  bool isDone = false;

  /// Apply one NDJSON event from Django.
  void apply(Map<String, dynamic> ev) {
    switch (ev['type']) {
      case 'meta':
        intent = ev['intent']?.toString() ?? '';
        status = ev['status']?.toString();
        registeredName = ev['registered_name']?.toString();
        seenAt = ev['seen_at']?.toString();
        className = ev['class_name']?.toString();
        otherLive = ev['other_live'] == true;
        final count = ev['count'];
        imageCount = count is num ? count.toInt() : null;
        audioExpected = ev['audio'] != false;
        break;

      case 'image':
        imageBase64 = ev['image']?.toString();
        imageType = ev['image_type']?.toString();
        break;

      case 'cards':
        final cards = ev['cards'];
        recallCards = cards is List
            ? cards
                .whereType<Map<String, dynamic>>()
                .map(RecallCard.fromJson)
                .toList()
            : const [];
        final object = ev['object'];
        recallObjectName =
            object is Map ? object['name']?.toString() : null;
        recallImageBase64 = ev['image']?.toString();
        recallSeenAtText = ev['seen_at_text']?.toString();
        break;

      case 'text':
        text = ev['response']?.toString() ?? '';
        break;

      case 'audio':
        audioBase64 = ev['audio']?.toString();
        audioType = ev['audio_type']?.toString();
        break;
 
      case 'error':
        error = ev['error']?.toString() ?? 'Unknown error.';
        break;

      case 'done':
        isDone = true;
        break;
    }

    notifyListeners();
  }

  void finish() {
    if (isDone) return;
    isDone = true;
    notifyListeners();
  }

  void fail(String message) {
    error = message;
    isDone = true;
    notifyListeners();
  }
}

class PromptException implements Exception {
  PromptException(this.message);
  final String message;

  @override
  String toString() => message;
}

class PromptService {
  /// POSTs the query and feeds every streamed event into [result].
  /// [onEvent] is called after the event has been applied.
  /// [source] is where the question came from: 'chat' (typed in the Ask
  /// screen: small talk is answered with text only, no voice) or
  /// 'voice' (Speak screen: every answer is also spoken).
  /// Throws [PromptException] for normal (non-stream) HTTP errors
  /// such as 400 / 401 / 500 that Django returns as plain JSON.
  static Future<void> send(
      String query,
      PromptResult result, {
        String source = 'voice',
        void Function(Map<String, dynamic> event)? onEvent,
      }) async {
    final response = await ApiService.dio.post<ResponseBody>(
      '/api/user_prompt/',
      // a Map, not FormData or jsonEncode(jsonEncode(...))
      data: {'query': query, 'source': source},
      options: Options(
        contentType: Headers.jsonContentType, // force application/json
        responseType: ResponseType.stream,
      ),
    );

    final body = response.data;

    if (body == null) {
      throw PromptException('Empty response from server.');
    }

    // --------------------------------------------------------
    // Plain JSON error (nothing was streamed)
    // --------------------------------------------------------
    if (response.statusCode != 200) {
      final raw = await utf8.decodeStream(body.stream.cast<List<int>>());

      String message = 'Server returned ${response.statusCode}.';

      try {
        final decoded = jsonDecode(raw);
        if (decoded is Map && decoded['error'] != null) {
          message = decoded['error'].toString();
        }
      } catch (_) {}

      throw PromptException(message);
    }

    // --------------------------------------------------------
    // NDJSON stream: one JSON object per line
    // --------------------------------------------------------
    final lines = body.stream
        .cast<List<int>>()
        .transform(utf8.decoder)
        .transform(const LineSplitter());

    await for (final line in lines) {
      final trimmed = line.trim();
      if (trimmed.isEmpty) continue;

      try {
        final ev = jsonDecode(trimmed);
        if (ev is! Map<String, dynamic>) continue;

        debugPrint('STREAM EVENT: ${ev['type']}');

        result.apply(ev);
        onEvent?.call(ev);
      } catch (e) {
        debugPrint('Bad stream line skipped: $e');
      }
    }

    result.finish();
  }
}