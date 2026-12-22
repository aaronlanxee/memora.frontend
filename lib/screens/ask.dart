import 'package:dio/dio.dart';
import 'package:flutter/material.dart';

import '../services/api_service.dart';
import '../services/prompt_stream.dart';
import 'package:memora/base/ui.dart';
import 'package:memora/theme.dart';

import 'result.dart';

class AskScreen extends StatefulWidget {
  const AskScreen({super.key});

  @override
  State<AskScreen> createState() => _AskScreenState();
}

class _AskScreenState extends State<AskScreen> {
  final TextEditingController _controller = TextEditingController();
  final ScrollController _scrollController = ScrollController();

  bool _isLoading = false;

  // Memora is writing a small-talk reply (shows a typing bubble)
  bool _aiTyping = false;

  final List<Map<String, dynamic>> _messages = [];

  @override
  void initState() {
    super.initState();
    _fetchMessages();
  }

  // ==========================================================
  // FETCH CHAT MESSAGES
  // ==========================================================

  Future<void> _fetchMessages() async {
    if (!mounted) return;

    try {
      final response =
      await ApiService.dio.get('/api/message_list/');

      if (response.statusCode == 200) {
        final data = response.data;

        final dynamic messageData =
        data is Map ? data['messages'] : null;

        if (messageData is! List) {
          _showError('Invalid message format received.');
          return;
        }

        final loadedMessages = <Map<String, dynamic>>[];

        for (final msg in messageData) {
          if (msg is Map) {
            loadedMessages.add({
              'id': msg['id'] ?? '',
              'content': msg['content']?.toString() ?? '',
              'is_ai': msg['is_ai'] == true,
              'created_at': msg['created_at'] ?? '',
              'image': msg['image'],
              'image_type': msg['image_type'],
            });
          }
        }

        if (!mounted) return;

        setState(() {
          _messages
            ..clear()
            ..addAll(loadedMessages);
        });

        _scrollToBottom();
      } else {
        _showError(
          'Failed to load messages: ${response.statusCode}',
        );
      }
    } on DioException catch (e) {
      _showError('Error loading messages: ${e.message}');
    } catch (e) {
      _showError('Error: $e');
    }
  }

  // ==========================================================
  // LOCAL (OPTIMISTIC) BUBBLES
  // Shown immediately; _fetchMessages() replaces them with the
  // saved versions once the stream is finished.
  // ==========================================================

  void _addLocalMessage(String content, {required bool isAi}) {
    if (!mounted || content.trim().isEmpty) return;

    setState(() {
      _messages.add({
        'id': '',
        'content': content,
        'is_ai': isAi,
        'created_at': '',
        'image': null,
        'image_type': null,
      });
    });

    _scrollToBottom();
  }

  // ==========================================================
  // SEND MESSAGE (STREAMED)
  // ==========================================================

  Future<void> _sendMessage() async {
    final text = _controller.text.trim();

    if (text.isEmpty || _isLoading) return;

    setState(() {
      _isLoading = true;
      _controller.clear();
    });

    // Show the user's own bubble right away.
    _addLocalMessage(text, isAi: false);

    final result = PromptResult();
    Future<void>? routeFuture;

    // Opens the result screen once. It listens to [result], so the
    // image / text / audio appear in it as they arrive.
    void openResultScreen() {
      if (routeFuture != null || !mounted) return;

      routeFuture = Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => ResultScreen(result: result),
        ),
      );
    }

    try {
      await PromptService.send(
        text,
        result,
        // Typed: small talk is answered with text only (no voice);
        // finding an object still gets the image + voice reply.
        source: 'chat',
        onEvent: (ev) {
          switch (ev['type']) {
          // "meta" is the first event and says what kind of question
          // it is. Finding an object opens the result screen right away
          // (image + text + voice). Small talk stays in the chat.
            case 'meta':
              if (result.isTalk) {
                if (mounted) setState(() => _aiTyping = true);
                _scrollToBottom();
              } else {
                openResultScreen();
              }
              break;

            case 'image':
              openResultScreen();
              break;

          // Small talk: the reply is just a chat bubble (no result
          // screen, no voice)
            case 'text':
              if (routeFuture == null) {
                if (mounted) setState(() => _aiTyping = false);
                _addLocalMessage(result.text, isAi: true);
              }
              break;

            case 'audio':
              if (result.hasAudio && !result.isTalk) openResultScreen();
              break;

            case 'error':
              if (routeFuture == null) {
                _showError(result.error ?? 'Request failed.');
              }
              break;
          }
        },
      );

      if (!mounted) return;

      // Wait until the user leaves the result screen (if it opened).
      if (routeFuture != null) {
        await routeFuture;
      }

      if (!mounted) return;

      await _fetchMessages();
    } on PromptException catch (e) {
      result.fail(e.message);
      if (mounted) _showError(e.message);
    } on DioException catch (e) {
      debugPrint('Dio error: ${e.message}');
      result.fail('Error sending message: ${e.message}');

      if (mounted) {
        _showError('Error sending message: ${e.message}');
      }
    } catch (e) {
      result.fail('Error: $e');

      if (mounted) {
        _showError('Error: $e');
      }
    } finally {
      if (mounted) {
        setState(() {
          _isLoading = false;
          _aiTyping = false;
        });

        _scrollToBottom();
      }
    }
  }

  // ==========================================================
  // SCROLL TO BOTTOM
  // ==========================================================

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted || !_scrollController.hasClients) return;

      await WidgetsBinding.instance.endOfFrame;

      if (!mounted || !_scrollController.hasClients) return;

      try {
        final position = _scrollController.position;
        final bottom = position.maxScrollExtent;

        if ((position.pixels - bottom).abs() > 1) {
          await _scrollController.animateTo(
            bottom,
            duration: const Duration(milliseconds: 450),
            curve: Curves.easeOutCubic,
          );
        }

        await WidgetsBinding.instance.endOfFrame;

        if (!mounted || !_scrollController.hasClients) return;

        final updatedPosition = _scrollController.position;
        final updatedBottom = updatedPosition.maxScrollExtent;

        if ((updatedPosition.pixels - updatedBottom).abs() > 2) {
          await _scrollController.animateTo(
            updatedBottom,
            duration: const Duration(milliseconds: 300),
            curve: Curves.easeOutCubic,
          );
        }
      } catch (e) {
        debugPrint('Scroll error: $e');
      }
    });
  }

  // ==========================================================
  // ERROR
  // ==========================================================

  void _showError(String message) {
    if (!mounted) return;

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message)),
    );
  }

  @override
  void dispose() {
    _controller.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  // ==========================================================
  // UI
  // ==========================================================

  static const _suggestions = [
    'Where is my bag?',
    'Where are my keys?',
    'Have you seen my mug?',
  ];

  void _useSuggestion(String text) {
    _controller.text = text;
    _sendMessage();
  }

  Widget _buildEmptyState() {
    return StateMessage(
      icon: Icons.chat_bubble_outline,
      title: 'Ask me anything',
      message: 'Ask where you left something, or just chat. '
          'Try one of these:',
      action: Wrap(
        alignment: WrapAlignment.center,
        spacing: Space.sm,
        runSpacing: Space.sm,
        children: [
          for (final suggestion in _suggestions)
            ActionChip(
              avatar: Icon(
                Icons.search_rounded,
                size: 20,
                color: context.colors.primary,
              ),
              label: Text(suggestion),
              onPressed: _isLoading ? null : () => _useSuggestion(suggestion),
            ),
        ],
      ),
    );
  }

  Widget _buildBubble(Map<String, dynamic> message) {
    final bool isAI = message['is_ai'] == true;
    final colors = context.colors;

    final background = isAI ? colors.surfaceContainer : colors.primary;
    final foreground = isAI ? colors.onSurface : colors.onPrimary;

    return Semantics(
      label: isAI ? 'Memora said' : 'You said',
      child: Align(
        alignment: isAI ? Alignment.centerLeft : Alignment.centerRight,
        child: Container(
          constraints: BoxConstraints(
            maxWidth: MediaQuery.of(context).size.width * 0.8,
          ),
          margin: const EdgeInsets.symmetric(
            vertical: Space.xs + 2,
            horizontal: Space.md,
          ),
          padding: const EdgeInsets.symmetric(
            vertical: Space.sm + 4,
            horizontal: Space.md,
          ),
          decoration: BoxDecoration(
            color: background,
            border: isAI
                ? Border.all(color: colors.outlineVariant, width: 1.5)
                : null,
            borderRadius: BorderRadius.only(
              topLeft: const Radius.circular(Radii.md + 4),
              topRight: const Radius.circular(Radii.md + 4),
              bottomLeft: Radius.circular(isAI ? 4 : Radii.md + 4),
              bottomRight: Radius.circular(isAI ? Radii.md + 4 : 4),
            ),
          ),
          child: Text(
            message['content']?.toString() ?? '',
            style: context.text.bodyLarge?.copyWith(color: foreground),
          ),
        ),
      ),
    );
  }

  /// "Memora is typing..." bubble while a small-talk reply is on its way
  Widget _buildTypingBubble() {
    final colors = context.colors;

    return Semantics(
      liveRegion: true,
      label: 'Memora is typing',
      excludeSemantics: true,
      child: Align(
        alignment: Alignment.centerLeft,
        child: Container(
          margin: const EdgeInsets.symmetric(
            vertical: Space.xs + 2,
            horizontal: Space.md,
          ),
          padding: const EdgeInsets.symmetric(
            vertical: Space.sm + 4,
            horizontal: Space.md,
          ),
          decoration: BoxDecoration(
            color: colors.surfaceContainer,
            border: Border.all(color: colors.outlineVariant, width: 1.5),
            borderRadius: const BorderRadius.only(
              topLeft: Radius.circular(Radii.md + 4),
              topRight: Radius.circular(Radii.md + 4),
              bottomLeft: Radius.circular(4),
              bottomRight: Radius.circular(Radii.md + 4),
            ),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              SizedBox(
                width: 16,
                height: 16,
                child: CircularProgressIndicator(
                  strokeWidth: 2,
                  color: colors.onSurfaceVariant,
                ),
              ),
              const SizedBox(width: Space.sm + 2),
              Text(
                'Memora is typing...',
                style: context.text.bodyLarge?.copyWith(
                  color: colors.onSurfaceVariant,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;

    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const ScreenHeader(
              title: 'Ask',
              subtitle: 'Type a question for Memora',
            ),
            Divider(height: 1, color: colors.outlineVariant),

            Expanded(
              child: _messages.isEmpty
                  ? (_isLoading
                  ? const Center(child: CircularProgressIndicator())
                  : _buildEmptyState())
                  : ListView.builder(
                controller: _scrollController,
                padding: const EdgeInsets.symmetric(
                  vertical: Space.md,
                ),
                itemCount: _messages.length + (_aiTyping ? 1 : 0),
                itemBuilder: (context, index) => index < _messages.length
                    ? _buildBubble(_messages[index])
                    : _buildTypingBubble(),
              ),
            ),

            // ---------------- INPUT BAR ----------------
            DecoratedBox(
              decoration: BoxDecoration(
                color: colors.surfaceContainer,
                border: Border(
                  top: BorderSide(color: colors.outlineVariant, width: 1.5),
                ),
              ),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(
                  Space.md, Space.sm + 4, Space.sm + 4, Space.sm + 4,
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _controller,
                        enabled: !_isLoading,
                        minLines: 1,
                        maxLines: 4,
                        textCapitalization: TextCapitalization.sentences,
                        textInputAction: TextInputAction.send,
                        style: context.text.bodyLarge,
                        decoration: const InputDecoration(
                          labelText: 'Your question',
                          hintText: 'e.g. Where is my bag?',
                          floatingLabelBehavior: FloatingLabelBehavior.auto,
                        ),
                        onSubmitted: (_) => _sendMessage(),
                      ),
                    ),

                    const SizedBox(width: Space.sm + 4),

                    SizedBox(
                      width: Space.touchLarge,
                      height: Space.touchLarge,
                      child: IconButton.filled(
                        tooltip: 'Send',
                        onPressed: _isLoading ? null : _sendMessage,
                        icon: _isLoading
                            ? SizedBox(
                          width: 22,
                          height: 22,
                          child: CircularProgressIndicator(
                            strokeWidth: 2.5,
                            color: colors.onSurface
                                .withValues(alpha: 0.6),
                          ),
                        )
                            : const Icon(Icons.send_rounded),
                        style: IconButton.styleFrom(
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(Radii.md),
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
