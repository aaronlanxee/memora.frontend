import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:memora/base/recall_card_stack.dart';
import 'package:memora/base/result_card.dart';
import 'package:memora/services/prompt_stream.dart';
import 'package:memora/theme.dart';

// The "cards" event exactly as Django streams it
final Map<String, dynamic> cardsEvent = {
  'type': 'cards',
  'object': {'id': 1, 'name': 'wallet', 'color': '#ff0000'},
  'image': null,
  'image_type': null,
  'seen_at': null,
  'seen_at_text': 'December 02, 2026 at 03:42 PM',
  'source': 'cctv',
  'cards': [
    {
      'id': 'companion',
      'kind': 'companion',
      'question':
          'Your phone was also in this picture. Did you pick them up together?',
      'hint': 'If you did, check where you left your phone.',
      'show_image': true,
      'audio_id': 'a000000000000001',
    },
    {
      'id': 'context',
      'kind': 'context',
      'question':
          'Your wallet was last seen here at 3:42 PM on December 2. What were you doing then?',
      'hint': 'Picture that moment.',
      'show_image': true,
      'audio_id': 'a000000000000002',
    },
    {
      'id': 'rest',
      'kind': 'rest',
      'question': 'Still not found? Take a short break.',
      'hint': 'Ask me again anytime.',
      'show_image': false,
      'audio_id': 'a000000000000003',
    },
  ],
};

/// Fake audio: the "bytes" of each card are its id's last digit
Future<Uint8List?> fakeLoader(String? id) async =>
    id == null ? null : Uint8List.fromList([int.parse(id.substring(15))]);

List<RecallCard> eventCards() => (cardsEvent['cards'] as List)
    .cast<Map<String, dynamic>>()
    .map(RecallCard.fromJson)
    .toList();

Widget app(Widget child) => MaterialApp(
      theme: memoraTheme(fontFamily: null),
      home: Scaffold(
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: child,
        ),
      ),
    );

void main() {
  testWidgets('each card is read aloud when it comes to the top',
      (tester) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 2.75;
    addTearDown(tester.view.reset);

    final played = <int>[];
    final loaded = <String?>[];

    await tester.pumpWidget(app(RecallCardStack(
      cards: eventCards(),
      height: 480,
      audioLoader: (id) {
        loaded.add(id);
        return fakeLoader(id);
      },
      onPlayAudio: (bytes) async => played.add(bytes.first),
    )));
    await tester.pumpAndSettle();

    // All cards' audio is fetched up front; card 1 is not played by the
    // stack (the server's reply audio already read it)
    expect(loaded, ['a000000000000001', 'a000000000000002', 'a000000000000003']);
    expect(played, isEmpty);

    // Swipe left: card 2 is read
    await tester.drag(find.textContaining('Your phone was also'), const Offset(-250, 0));
    await tester.pumpAndSettle();
    expect(played, [2]);

    // Next: card 3 is read
    await tester.tap(find.text('Next'));
    await tester.pumpAndSettle();
    expect(played, [2, 3]);

    // Speaker button reads the current card again
    await tester.tap(find.byTooltip('Read this card aloud'));
    await tester.pumpAndSettle();
    expect(played, [2, 3, 3]);

    // Back: card 2 is read again
    await tester.tap(find.text('Back'));
    await tester.pumpAndSettle();
    expect(played, [2, 3, 3, 2]);
  });

  test('PromptResult reads the cards event', () {
    final result = PromptResult()
      ..apply({'type': 'meta', 'intent': 'recall_cards', 'audio': true})
      ..apply(cardsEvent);

    expect(result.hasCards, isTrue);
    expect(result.recallCards, hasLength(3));
    expect(result.recallCards.first.kind, 'companion');
    expect(result.recallCards.first.showImage, isTrue);
    expect(result.recallCards.first.audioId, 'a000000000000001');
    expect(result.recallObjectName, 'wallet');
    expect(result.recallSeenAtText, 'December 02, 2026 at 03:42 PM');
  });

  testWidgets('swipe left shows the next card, swipe right goes back',
      (tester) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 2.75;
    addTearDown(tester.view.reset);

    final result = PromptResult()..apply(cardsEvent);

    await tester.pumpWidget(app(ResultCard(result: result)));

    expect(find.textContaining('Your phone was also'), findsOneWidget);
    expect(find.text('CARD 1 OF 3'), findsOneWidget);

    // Swipe the top card left
    await tester.drag(
      find.textContaining('Your phone was also'),
      const Offset(-250, 0),
    );
    await tester.pumpAndSettle();

    expect(find.textContaining('What were you doing then?'), findsOneWidget);
    expect(find.text('CARD 2 OF 3'), findsOneWidget);

    // Swipe right: back to the first card
    await tester.drag(
      find.textContaining('What were you doing then?'),
      const Offset(250, 0),
    );
    await tester.pumpAndSettle();

    expect(find.text('CARD 1 OF 3'), findsOneWidget);

    // A short drag springs back and stays on the same card
    await tester.drag(
      find.textContaining('Your phone was also'),
      const Offset(-40, 0),
    );
    await tester.pumpAndSettle();

    expect(find.text('CARD 1 OF 3'), findsOneWidget);
  });

  testWidgets('Next / Back buttons and Start over on the last card',
      (tester) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 2.75;
    addTearDown(tester.view.reset);

    final cards = (cardsEvent['cards'] as List)
        .cast<Map<String, dynamic>>()
        .map(RecallCard.fromJson)
        .toList();

    await tester.pumpWidget(app(RecallCardStack(cards: cards, height: 480)));

    await tester.tap(find.text('Next'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Next'));
    await tester.pumpAndSettle();

    expect(find.text('CARD 3 OF 3'), findsOneWidget);
    expect(find.text('Start over'), findsOneWidget);

    await tester.tap(find.text('Back'));
    await tester.pumpAndSettle();
    expect(find.text('CARD 2 OF 3'), findsOneWidget);

    await tester.tap(find.text('Next'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Start over'));
    await tester.pumpAndSettle();
    expect(find.text('CARD 1 OF 3'), findsOneWidget);
  });
}
