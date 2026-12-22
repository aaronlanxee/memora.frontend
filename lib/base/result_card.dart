import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../services/prompt_stream.dart';
import '../theme.dart';
import 'recall_card_stack.dart';

/// One card holding everything the user needs to read about an answer:
/// what the picture shows (status banner), the CCTV picture itself
/// (zoomable) and the answer text. Without a picture it holds just the
/// text. Fills in live as the streamed [result] arrives.
///
/// Used by the Result screen and the Speak screen.
class ResultCard extends StatefulWidget {
  const ResultCard({
    super.key,
    required this.result,
    this.showWaiting = true,
    this.onPlayCardAudio,
  });

  final PromptResult result;

  /// Plays a recall card's audio with the screen's own player (see
  /// RecallCardStack.onPlayAudio)
  final CardAudioPlayer? onPlayCardAudio;

  /// Show "Searching..." / "Thinking..." placeholders while waiting
  final bool showWaiting;

  @override
  State<ResultCard> createState() => _ResultCardState();
}

class _ResultCardState extends State<ResultCard> {
  Uint8List? _imageBytes;
  String? _decodedFrom;

  PromptResult get _result => widget.result;

  @override
  void initState() {
    super.initState();
    _result.addListener(_onResultChanged);
    _onResultChanged();
  }

  @override
  void didUpdateWidget(ResultCard oldWidget) {
    super.didUpdateWidget(oldWidget);

    if (oldWidget.result != widget.result) {
      oldWidget.result.removeListener(_onResultChanged);
      widget.result.addListener(_onResultChanged);
      _imageBytes = null;
      _decodedFrom = null;
      _onResultChanged();
    }
  }

  @override
  void dispose() {
    _result.removeListener(_onResultChanged);
    super.dispose();
  }

  void _onResultChanged() {
    if (!mounted) return;

    final raw = _result.imageBase64;

    if (raw != null && raw.isNotEmpty && raw != _decodedFrom) {
      _decodedFrom = raw;

      try {
        var data = raw.trim();
        if (data.startsWith('data:')) data = data.split(',').last;
        _imageBytes = base64Decode(data);
      } catch (e) {
        debugPrint('IMAGE DECODING ERROR: $e');
      }
    }

    setState(() {});
  }

  // ==========================================================
  // STATUS BANNER
  // ==========================================================

  /// A coloured label above the picture so the user can tell at a glance
  /// whether it shows THEIR object (live / last seen) or a different
  /// object of the same kind. Colours match the boxes drawn on the image:
  /// green = live, red = last seen, orange = not yours.
  Widget? _statusBanner() {
    final kind = _result.className ?? 'object';
    final name = _result.registeredName ?? 'your $kind';

    final status = context.status;

    late final Color color;
    late final Color background;
    late final IconData icon;
    late final String title;
    late final String subtitle;

    if (_result.isLive) {
      color = status.success;
      background = status.successContainer;
      icon = Icons.videocam_outlined;
      title = _result.status == 'live in camera'
          ? 'Visible now on the camera'
          : 'Visible now on the CCTV';
      subtitle = name;
    } else if (_result.isLastSeen) {
      color = status.danger;
      background = status.dangerContainer;
      icon = Icons.history_rounded;
      title = 'Last seen';
      subtitle = _result.otherLive
          ? '$name (another $kind is on the CCTV now, but it isn\'t yours)'
          : name;
    } else if (_result.isDifferentObject) {
      color = status.warning;
      background = status.warningContainer;
      icon = Icons.do_not_disturb_on_outlined;
      title = 'Not your $kind';
      subtitle = _result.status == 'different_object_live'
          ? 'This $kind is visible now, but it isn\'t the one you registered.'
          : 'This $kind was seen before, but it isn\'t the one you registered.';
    } else {
      return null;
    }

    // Text + icon, never colour alone, says what the picture shows
    return Semantics(
      liveRegion: true,
      label: '$title. $subtitle',
      excludeSemantics: true,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.symmetric(
          horizontal: Space.md,
          vertical: Space.sm + 4,
        ),
        decoration: BoxDecoration(
          color: background,
          border: Border.all(color: color, width: 2),
          borderRadius: BorderRadius.circular(Radii.md),
        ),
        child: Row(
          children: [
            Icon(icon, color: color, size: 30),
            const SizedBox(width: Space.sm + 4),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: context.text.titleLarge?.copyWith(color: color),
                  ),
                  Text(
                    subtitle,
                    style: context.text.bodyMedium?.copyWith(
                      color: context.colors.onSurface,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  // ==========================================================
  // RECALL CARDS
  // ==========================================================

  Widget _recallCards() {
    final intro = _result.hasText
        ? _result.text
        : 'Let\'s try to remember together. Swipe left to go through the cards.';

    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          intro,
          style: context.text.titleMedium?.copyWith(height: 1.4),
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: Space.lg),
        RecallCardStack(
          cards: _result.recallCards,
          imageBase64: _result.recallImageBase64,
          seenAtText: _result.recallSeenAtText,
          objectName: _result.recallObjectName,
          height: recallStackHeight(context),
          onPlayAudio: widget.onPlayCardAudio,
        ),
      ],
    );
  }

  // ==========================================================
  // CARD
  // ==========================================================

  @override
  Widget build(BuildContext context) {
    // "I still can't find it": swipeable recall cards instead of the
    // usual picture + answer
    if (_result.hasCards) return _recallCards();

    final bool waiting = !_result.isDone && _result.error == null;

    // Image is expected for find_object when it has not failed. The
    // "meta" event says how many images are coming: with 0 (not
    // registered, not found, ...) there is nothing to wait for.
    final bool imagePending = widget.showWaiting &&
        waiting &&
        _imageBytes == null &&
        _result.expectsImage &&
        (_result.intent.isEmpty || _result.intent == 'find_object');

    final banner = _imageBytes != null ? _statusBanner() : null;

    // Shape / border come from the app's cardTheme (flat, teal border);
    // card colour comes from the theme (white / dark card).
    return Card(
      margin: EdgeInsets.zero,

      child: Padding(
        padding: const EdgeInsets.all(18),

        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            // ------------------------------------------------
            // ZOOMABLE CCTV DETECTION IMAGE
            // ------------------------------------------------
            if (_imageBytes != null) ...[
              if (banner != null) ...[
                banner,
                const SizedBox(height: 14),
              ],

              ClipRRect(
                borderRadius: BorderRadius.circular(12),

                child: InteractiveViewer(
                  minScale: 1.0,
                  maxScale: 5.0,
                  boundaryMargin: const EdgeInsets.all(20),
                  clipBehavior: Clip.none,
                  panEnabled: true,
                  scaleEnabled: true,

                  child: Image.memory(
                    _imageBytes!,
                    width: double.infinity,
                    fit: BoxFit.contain,
                    gaplessPlayback: true,
                    errorBuilder: (context, error, stackTrace) {
                      return const Text(
                        'Unable to display the detected image.',
                      );
                    },
                  ),
                ),
              ),

              const SizedBox(height: 8),

              Text(
                'Pinch to zoom or drag to view details',
                style: context.text.bodySmall?.copyWith(
                  color: context.colors.onSurfaceVariant,
                ),
              ),

              const SizedBox(height: 14),

              Divider(color: context.colors.outlineVariant, thickness: 1.5),

              const SizedBox(height: 14),
            ] else if (imagePending) ...[
              const SizedBox(height: 20),
              const CircularProgressIndicator(),
              const SizedBox(height: 12),
              Text(
                'Searching for your object...',
                style: context.text.bodyLarge?.copyWith(
                  color: context.colors.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: 20),
            ],

            // ------------------------------------------------
            // AI TEXT RESPONSE
            // ------------------------------------------------
            if (_result.hasText)
              Text(
                _result.text,
                style: context.text.titleLarge?.copyWith(
                  fontWeight: FontWeight.w500,
                  height: 1.4,
                ),
                textAlign: TextAlign.center,
              )
            else if (_result.error != null)
              Text(
                _result.error!,
                style: context.text.bodyLarge?.copyWith(
                  color: context.colors.error,
                ),
                textAlign: TextAlign.center,
              )
            else if (widget.showWaiting && waiting && !imagePending)
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  ),
                  const SizedBox(width: Space.sm + 2),
                  Flexible(
                    child: Text(
                      _result.isTalk
                          ? 'Thinking...'
                          : 'Describing where it is...',
                      style: context.text.bodyLarge?.copyWith(
                        color: context.colors.onSurfaceVariant,
                      ),
                    ),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}
