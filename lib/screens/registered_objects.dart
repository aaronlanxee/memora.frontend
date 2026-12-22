
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:memora/screens/register_object.dart';
import 'package:memora/base/ui.dart';
import 'package:memora/theme.dart';
import 'package:memora/services/api_service.dart';

class RegisteredObjectsScreen extends StatefulWidget {
  const RegisteredObjectsScreen({super.key});

  @override
  State<RegisteredObjectsScreen> createState() =>
      _RegisteredObjectsScreenState();
}

class _RegisteredObjectsScreenState
    extends State<RegisteredObjectsScreen> {

  List<dynamic> _registeredObjects = [];

  bool _isLoading = true;
  String? _errorMessage;

  // Tracks objects currently being deleted.
  final Set<int> _deletingObjects = {};

  @override
  void initState() {
    super.initState();
    _fetchRegisteredObjects();
  }

  // ------------------------------------------
  // FETCH REGISTERED OBJECTS
  // ------------------------------------------

  Future<void> _fetchRegisteredObjects() async {
    if (!mounted) return;

    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final response = await ApiService.dio.get(
        '/api/get_registered_objects/',
      );

      final data = response.data;

      if (data is! Map || data['registered_objects'] is! List) {
        throw Exception('Invalid response format.');
      }

      if (!mounted) return;

      setState(() {
        _registeredObjects =
        data['registered_objects'] as List<dynamic>;
        _isLoading = false;
      });

    } catch (e) {
      debugPrint('Error fetching registered objects: $e');

      if (!mounted) return;

      setState(() {
        _errorMessage = 'Failed to load registered objects.';
        _isLoading = false;
      });
    }
  }

  // ------------------------------------------
  // REMOVE REGISTERED OBJECT
  // ------------------------------------------

  Future<void> _removeObject(
      int objectId,
      String objectName,
      ) async {

    // Confirmation dialog
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (context) {
        return AlertDialog(
          icon: Icon(
            Icons.delete_outline,
            size: 36,
            color: context.status.danger,
          ),
          title: Text('Remove "$objectName"?'),
          content: const Text(
            'Memora will stop looking for this item. '
                'You can register it again later.',
          ),
          actionsPadding: const EdgeInsets.fromLTRB(
            Space.md, 0, Space.md, Space.md,
          ),
          actions: [
            TextButton(
              onPressed: () {
                Navigator.pop(context, false);
              },
              child: const Text('Keep it'),
            ),
            FilledButton.icon(
              onPressed: () {
                Navigator.pop(context, true);
              },
              icon: const Icon(Icons.delete_outline),
              label: const Text('Remove'),
              style: FilledButton.styleFrom(
                backgroundColor: context.status.danger,
                foregroundColor: context.colors.onError,
              ),
            ),
          ],
        );
      },
    );

    if (confirmed != true) return;

    if (!mounted) return;

    setState(() {
      _deletingObjects.add(objectId);
    });

    try {
      // Send object ID to Django backend.

      final response = await ApiService.dio.post(
        '/api/remove_objects/',
        data: jsonEncode({
          'object_id': objectId,
        }),
        options: Options(
          contentType: Headers.jsonContentType,
        ),
      );

      debugPrint('REMOVE STATUS: ${response.statusCode}');
      debugPrint('REMOVE RESPONSE: ${response.data}');


      if (response.statusCode == 200) {

        if (!mounted) return;

        // Remove object from local list.
        setState(() {
          _registeredObjects.removeWhere(
                (object) => object['id'] == objectId,
          );
        });

        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('"$objectName" was removed.'),
          ),
        );

      } else {
        throw Exception('Failed to remove object.');
      }

    } catch (e) {
      debugPrint('Error removing object: $e');

      if (!mounted) return;

      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Could not remove the item. Please try again.'),
        ),
      );

    } finally {
      if (mounted) {
        setState(() {
          _deletingObjects.remove(objectId);
        });
      }
    }
  }

  // ------------------------------------------
  // BUILD OBJECT IMAGE
  // ------------------------------------------

  Widget _buildObjectImage(dynamic imageBase64) {

    if (imageBase64 == null ||
        imageBase64 is! String ||
        imageBase64.isEmpty) {
      return _buildImagePlaceholder();
    }

    try {
      String base64String = imageBase64;

      if (base64String.startsWith('data:') &&
          base64String.contains(',')) {
        base64String = base64String.split(',').last;
      }

      final imageBytes = base64Decode(base64String);

      return Image.memory(
        imageBytes,
        fit: BoxFit.cover,
        width: double.infinity,
        height: double.infinity,
        errorBuilder: (context, error, stackTrace) {
          return _buildImagePlaceholder();
        },
      );

    } catch (e) {
      debugPrint('Error decoding object image: $e');
      return _buildImagePlaceholder();
    }
  }

  // ------------------------------------------
  // MAIN UI
  // ------------------------------------------

  Future<void> _openRegister() async {
    final result = await Navigator.push(
      context,
      MaterialPageRoute(
        builder: (context) => const RegisterObjectScreen(),
      ),
    );

    if (result == true) {
      _fetchRegisteredObjects();
    }
  }

  @override
  Widget build(BuildContext context) {
    final count = _registeredObjects.length;

    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ScreenHeader(
              title: 'My items',
              subtitle: _isLoading || _errorMessage != null
                  ? 'Things Memora looks for on the camera'
                  : count == 1
                  ? '1 item Memora looks for'
                  : '$count items Memora looks for',
              trailing: IconButton(
                onPressed: _isLoading ? null : _fetchRegisteredObjects,
                tooltip: 'Refresh',
                icon: const Icon(Icons.refresh_rounded),
              ),
            ),
            Expanded(child: _buildBody()),
          ],
        ),
      ),

      floatingActionButton: FloatingActionButton.extended(
        onPressed: _openRegister,
        icon: const Icon(Icons.add_rounded, size: 28),
        label: const Text('Add item'),
      ),
    );
  }

  // ------------------------------------------
  // BODY
  // ------------------------------------------

  Widget _buildBody() {

    if (_isLoading) {
      return const Center(
        child: CircularProgressIndicator(),
      );
    }

    if (_errorMessage != null) {
      return StateMessage(
        icon: Icons.cloud_off_rounded,
        isError: true,
        title: "Couldn't load your items",
        message: 'Check that your phone is connected, then try again.',
        action: OutlinedButton.icon(
          onPressed: _fetchRegisteredObjects,
          icon: const Icon(Icons.refresh_rounded),
          label: const Text('Try again'),
        ),
      );
    }

    if (_registeredObjects.isEmpty) {
      return StateMessage(
        icon: Icons.inventory_2_outlined,
        title: 'No items yet',
        message: 'Add a photo of something you often misplace, like '
            'your keys, glasses or bag. Memora will watch for it.',
        action: FilledButton.icon(
          onPressed: _openRegister,
          icon: const Icon(Icons.add_rounded),
          label: const Text('Add your first item'),
        ),
      );
    }

    return RefreshIndicator(
      onRefresh: _fetchRegisteredObjects,

      child: GridView.builder(
        // Bottom padding keeps the last row clear of the Add button
        padding: const EdgeInsets.fromLTRB(
          Space.md, Space.sm, Space.md, 112,
        ),

        gridDelegate:
        const SliverGridDelegateWithMaxCrossAxisExtent(
          maxCrossAxisExtent: 240,
          mainAxisSpacing: Space.md,
          crossAxisSpacing: Space.md,
          childAspectRatio: 0.74,
        ),

        itemCount: _registeredObjects.length,

        itemBuilder: (context, index) {

          final object = _registeredObjects[index];

          final String name =
          (object['name'] ?? 'Unnamed item').toString();

          final dynamic imageBase64 = object['image'];

          // Box colour the camera draws this item in (picked by the
          // server when the item was registered)
          final Color? boxColor = _parseHexColor(object['color']);

          final int? objectId = int.tryParse(
            object['id']?.toString() ?? '',
          );

          final bool isDeleting = objectId != null &&
              _deletingObjects.contains(objectId);

          return Card(
            clipBehavior: Clip.antiAlias,

            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [

                // OBJECT IMAGE
                Expanded(
                  child: Semantics(
                    image: true,
                    label: 'Photo of $name',
                    child: ColoredBox(
                      color: context.colors.surfaceContainerHigh,
                      child: _buildObjectImage(imageBase64),
                    ),
                  ),
                ),

                // NAME + REMOVE
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    Space.md, Space.sm, Space.xs, Space.sm,
                  ),

                  child: Row(
                    children: [
                      if (boxColor != null) ...[
                        _buildColorSwatch(boxColor, name),
                        const SizedBox(width: Space.sm),
                      ],
                      Expanded(
                        child: Text(
                          name,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: context.text.titleMedium,
                        ),
                      ),
                      IconButton(
                        onPressed: objectId == null || isDeleting
                            ? null
                            : () => _removeObject(objectId, name),
                        tooltip: 'Remove $name',
                        icon: isDeleting
                            ? SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: context.status.danger,
                          ),
                        )
                            : Icon(
                          Icons.delete_outline,
                          color: context.status.danger,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }

  // ------------------------------------------
  // BOX COLOUR SWATCH
  // ------------------------------------------

  /// "#RRGGBB" -> Color, or null if missing / invalid.
  Color? _parseHexColor(dynamic value) {
    if (value is! String) return null;

    final hex = value.trim().replaceFirst('#', '');
    if (hex.length != 6) return null;

    final rgb = int.tryParse(hex, radix: 16);
    return rgb == null ? null : Color(0xFF000000 | rgb);
  }

  Widget _buildColorSwatch(Color color, String name) {
    return Tooltip(
      message: 'Camera box colour',
      child: Semantics(
        label: 'Camera box colour for $name',
        child: Container(
          width: 20,
          height: 20,
          decoration: BoxDecoration(
            color: color,
            shape: BoxShape.circle,
            // Outline keeps light colours visible on a white card
            border: Border.all(color: context.colors.outline, width: 1.5),
          ),
        ),
      ),
    );
  }

  // ------------------------------------------
  // IMAGE PLACEHOLDER
  // ------------------------------------------

  Widget _buildImagePlaceholder() {
    return Container(
      color: context.colors.surfaceContainerHigh,
      width: double.infinity,
      alignment: Alignment.center,
      child: Icon(
        Icons.image_not_supported_outlined,
        size: 48,
        color: context.colors.onSurfaceVariant,
      ),
    );
  }
}
