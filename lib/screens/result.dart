import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:audioplayers/audioplayers.dart';

import 'package:memora/base/result_card.dart';
import 'package:memora/services/prompt_stream.dart';
import 'package:memora/theme.dart';

class ResultScreen extends StatefulWidget {
  /// Filled in progressively by PromptService (image -> text -> audio).
  final PromptResult result;

  const ResultScreen({
    super.key,
    required this.result,
  });

  @override
  State<ResultScreen> createState() => ResultScreenState();
}

class ResultScreenState extends State<ResultScreen> {
  final AudioPlayer _audioPlayer = AudioPlayer();

  Uint8List? _audioBytes;

  bool _isPlaying = false;
  bool _hasAudio = false;
  bool _isLoadingAudio = false;
  bool _audioAutoPlayed = false;

  PromptResult get _result => widget.result;

  @override
  void initState() {
    super.initState();

    // Pick up anything that already arrived before this screen opened,
    // and everything that arrives later.
    _result.addListener(_onResultChanged);
    _onResultChanged();

    // Listen for audio completion.
    _audioPlayer.onPlayerComplete.listen((event) {
      if (mounted) {
        setState(() {
          _isPlaying = false;
        });
      }
    });

    // Listen for audio playback state.
    _audioPlayer.onPlayerStateChanged.listen((state) {
      if (mounted) {
        setState(() {
          _isPlaying = state == PlayerState.playing;
        });
      }
    });
  }

  // ==========================================================
  // REACT TO NEW STREAMED DATA
  // ==========================================================

  void _onResultChanged() {
    if (!mounted) return;

    var changed = false;

    // Audio arrived
    if (!_hasAudio && _result.hasAudio) {
      _decodeAudio();
      changed = true;

      // Automatically play audio the moment it arrives (once).
      if (_hasAudio && !_audioAutoPlayed) {
        _audioAutoPlayed = true;

        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) _playAudio();
        });
      }
    }

    // Text / error / done changed -> just rebuild
    setState(() {});

    if (changed) {
      debugPrint(
        "RESULT UPDATED: audio=$_hasAudio",
      );
    }
  }

  // ==========================================================
  // DECODE SERVER AUDIO
  // ==========================================================

  void _decodeAudio() {
    final raw = _result.audioBase64;

    debugPrint("========== RESULT SCREEN ==========");
    debugPrint("RESPONSE: ${_result.text}");
    debugPrint("AUDIO TYPE: ${_result.audioType}");
    debugPrint("AUDIO LENGTH: ${raw?.length ?? 0}");

    if (raw == null || raw.trim().isEmpty) {
      _hasAudio = false;
      debugPrint("AUDIO NOT RECEIVED");
      return;
    }

    try {
      String audioData = raw.trim();

      // Support Base64 data URI.
      if (audioData.startsWith('data:')) {
        audioData = audioData.split(',').last;
      }

      _audioBytes = base64Decode(audioData);

      if (_audioBytes == null || _audioBytes!.isEmpty) {
        _hasAudio = false;
        debugPrint("DECODED AUDIO IS EMPTY");
        return;
      }

      _hasAudio = true;

      debugPrint("AUDIO DECODED SUCCESSFULLY");
      debugPrint(
        "DECODED AUDIO SIZE: ${_audioBytes!.length}",
      );
    } catch (e) {
      _hasAudio = false;
      debugPrint("AUDIO DECODING ERROR: $e");
    }

    debugPrint("HAS AUDIO: $_hasAudio");
    debugPrint("===================================");
  }

  // ==========================================================
  // PLAY SERVER AUDIO
  // ==========================================================

  Future<void> _playAudio() async {
    if (!_hasAudio || _audioBytes == null) {
      debugPrint("NO AUDIO AVAILABLE");
      return;
    }

    if (_isLoadingAudio) return;

    try {
      setState(() {
        _isLoadingAudio = true;
      });

      debugPrint("STARTING AUDIO PLAYBACK...");
      debugPrint("AUDIO FORMAT: ${_result.audioType}");

      await _audioPlayer.stop();

      await _audioPlayer.play(
        BytesSource(_audioBytes!),
      );

      debugPrint("AUDIO PLAY COMMAND SENT");
    } catch (e) {
      debugPrint("AUDIO PLAYBACK ERROR: $e");

      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text("Unable to play audio: $e"),
          ),
        );
      }
    } finally {
      if (mounted) {
        setState(() {
          _isLoadingAudio = false;
        });
      }
    }
  }

  // ==========================================================
  // RECALL CARD AUDIO (same player: never two voices at once)
  // ==========================================================

  Future<void> _playCardAudio(Uint8List bytes) async {
    try {
      await _audioPlayer.stop();
      await _audioPlayer.play(BytesSource(bytes));
    } catch (e) {
      debugPrint("CARD AUDIO PLAYBACK ERROR: $e");
    }
  }

  // ==========================================================
  // STOP AUDIO
  // ==========================================================

  Future<void> _stopAudio() async {
    try {
      await _audioPlayer.stop();

      if (mounted) {
        setState(() {
          _isPlaying = false;
        });
      }
    } catch (e) {
      debugPrint("STOP AUDIO ERROR: $e");
    }
  }

  // ==========================================================
  // DISPOSE
  // ==========================================================

  @override
  void dispose() {
    _result.removeListener(_onResultChanged);
    _audioPlayer.dispose();
    super.dispose();
  }

  // ==========================================================
  // UI
  // ==========================================================

  @override
  Widget build(BuildContext context) {
    final bool waiting = !_result.isDone && _result.error == null;

    return Scaffold(

      appBar: AppBar(
        title: const Text('Result'),
        centerTitle: true,
      ),

      body: SafeArea(
        // LayoutBuilder + minHeight keeps the card vertically centred when
        // it is short (text only) and lets the page scroll when it is tall.
        child: LayoutBuilder(
          builder: (context, constraints) {
            return SingleChildScrollView(
              padding: const EdgeInsets.all(16),

              child: ConstrainedBox(
                constraints: BoxConstraints(
                  minHeight: constraints.maxHeight - 32,
                ),

                child: Center(
                  child: ConstrainedBox(
                    // Don't stretch too wide on tablets
                    constraints: const BoxConstraints(maxWidth: 600),

                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        // ==========================================
                        // RESULT CARD (image + text)
                        // ==========================================
                        ResultCard(
                          result: _result,
                          onPlayCardAudio: _playCardAudio,
                        ),

                        // ==========================================
                        // AUDIO CONTROLS (only when a voice reply is
                        // coming: typed small talk is text only)
                        // ==========================================
                        if (_result.audioExpected) ...[
                          const SizedBox(height: Space.lg),
                          _audioControls(waiting),
                        ],

                        const SizedBox(height: Space.sm + 4),

                        // ==========================================
                        // BACK BUTTON
                        // ==========================================
                        TextButton(
                          onPressed: () {
                            Navigator.of(context).pop();
                          },

                          child: const Text('Back'),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            );
          },
        ),
      ),
    );
  }

  // ==========================================================
  // AUDIO CONTROLS
  // ==========================================================

  Widget _audioControls(bool waiting) {
    final muted = context.colors.onSurfaceVariant;

    if (_hasAudio) {
      return SizedBox(
        height: Space.touchLarge,
        child: FilledButton.tonalIcon(
          onPressed: _isLoadingAudio
              ? null
              : (_isPlaying
              ? _stopAudio
              : _playAudio),

          icon: _isLoadingAudio
              ? const SizedBox(
            width: 20,
            height: 20,
            child: CircularProgressIndicator(
              strokeWidth: 2,
            ),
          )
              : Icon(
            _isPlaying
                ? Icons.stop_rounded
                : Icons.volume_up_rounded,
            size: 26,
          ),

          label: Text(
            _isLoadingAudio
                ? 'Loading audio...'
                : (_isPlaying
                ? 'Stop audio'
                : 'Play again'),
          ),

          style: FilledButton.styleFrom(
            padding: const EdgeInsets.symmetric(horizontal: Space.xl),
          ),
        ),
      );
    }

    if (waiting && _result.error == null) {
      // Audio is generated last, so it may still be coming.
      return Column(
        children: [
          const SizedBox(
            width: 20,
            height: 20,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),

          const SizedBox(height: Space.sm),

          Text(
            'Preparing audio...',
            style: context.text.bodyMedium?.copyWith(color: muted),
          ),
        ],
      );
    }

    return Column(
      children: [
        ExcludeSemantics(
          child: Icon(
            Icons.volume_off_outlined,
            size: 32,
            color: muted,
          ),
        ),

        const SizedBox(height: Space.sm),

        Text(
          'Audio is not available.',
          style: context.text.bodyMedium?.copyWith(color: muted),
        ),
      ],
    );
  }
}
