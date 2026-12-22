
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:memora/services/api_service.dart';
import 'package:memora/base/form_widgets.dart';
import 'package:memora/base/ui.dart';
import 'package:memora/theme.dart';

class RegisterObjectScreen extends StatefulWidget {
  const RegisterObjectScreen({super.key});

  @override
  State<RegisterObjectScreen> createState() =>
      _RegisterObjectScreenState();
}

class _RegisterObjectScreenState extends State<RegisterObjectScreen> {
  final TextEditingController _nameController = TextEditingController();
  final ImagePicker _imagePicker = ImagePicker();

  File? _selectedImage;

  bool _isSubmitting = false;

  // Inline errors (stay visible next to the field they belong to)
  String? _nameError;
  String? _photoError;
  String? _formError;

  @override
  void dispose() {
    _nameController.dispose();
    super.dispose();
  }

  // Capture an image using the camera.
  Future<void> _captureImage() async {
    try {
      final XFile? image = await _imagePicker.pickImage(
        source: ImageSource.camera,
        imageQuality: 85,
        maxWidth: 1200,
      );

      if (image != null && mounted) {
        setState(() {
          _selectedImage = File(image.path);
          _photoError = null;
        });
      }
    } catch (e) {
      _showMessage('Unable to open camera: $e');
    }
  }

  // Select an existing image from the gallery.
  Future<void> _uploadImage() async {
    try {
      final XFile? image = await _imagePicker.pickImage(
        source: ImageSource.gallery,
        imageQuality: 85,
        maxWidth: 1200,
      );

      if (image != null && mounted) {
        setState(() {
          _selectedImage = File(image.path);
          _photoError = null;
        });
      }
    } catch (e) {
      _showMessage('Unable to select image: $e');
    }
  }

  // Display camera and gallery options.
  void _showImageOptions() {
    showModalBottomSheet(
      context: context,
      builder: (context) {
        return SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(
              Space.md, 0, Space.md, Space.md,
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    Space.sm, 0, Space.sm, Space.sm,
                  ),
                  child: Text(
                    'Add a photo',
                    style: context.text.titleLarge,
                  ),
                ),
                ListTile(
                  leading: const Icon(Icons.photo_camera_outlined, size: 28),
                  title: const Text('Take a photo'),
                  onTap: () {
                    Navigator.pop(context);
                    _captureImage();
                  },
                ),
                ListTile(
                  leading: const Icon(Icons.photo_library_outlined, size: 28),
                  title: const Text('Choose from gallery'),
                  onTap: () {
                    Navigator.pop(context);
                    _uploadImage();
                  },
                ),
                if (_selectedImage != null)
                  ListTile(
                    leading: Icon(
                      Icons.delete_outline,
                      color: context.status.danger,
                      size: 28,
                    ),
                    title: Text(
                      'Remove photo',
                      style: TextStyle(color: context.status.danger),
                    ),
                    onTap: () {
                      Navigator.pop(context);
                      setState(() {
                        _selectedImage = null;
                      });
                    },
                  ),
              ],
            ),
          ),
        );
      },
    );
  }

  // Submit the object to the Django backend.
  Future<void> _registerObject() async {
    final String name = _nameController.text.trim();

    setState(() {
      _nameError = name.isEmpty ? 'Please give the item a name.' : null;
      _photoError = _selectedImage == null
          ? 'Please take or choose a photo of the item.'
          : null;
      _formError = null;
    });

    if (name.isEmpty || _selectedImage == null) {
      return;
    }

    setState(() {
      _isSubmitting = true;
    });

    try {
      final formData = FormData.fromMap({
        'name': name,
        'image': await MultipartFile.fromFile(
          _selectedImage!.path,
          filename: _selectedImage!.path.split(Platform.pathSeparator).last,
        ),
      });

      final response = await ApiService.dio.post(
        '/api/register_object/',
        data: formData,
      );

      if (!mounted) return;

      if (response.statusCode != null &&
          response.statusCode! >= 200 &&
          response.statusCode! < 300) {
        // The server may warn that the photo can't be used yet
        final data = response.data;
        final warning = data is Map ? data['warning']?.toString() : null;

        _showMessage(
          warning == null || warning.isEmpty
              ? '"$name" was added. Memora will look for it.'
              : warning,
        );

        _nameController.clear();

        setState(() {
          _selectedImage = null;
        });

        // Return to the previous screen after successful registration.
        Navigator.pop(context, true);
      } else {
        setState(() => _formError = 'Could not add the item.');
      }
    } on DioException catch (e) {
      debugPrint('Registration error: ${e.response?.data ?? e.message}');

      if (!mounted) return;

      final responseData = e.response?.data;
      String message = 'Could not add the item. Please try again.';

      if (responseData is Map) {
        message = responseData['error']?.toString() ??
            responseData['detail']?.toString() ??
            message;
      }

      setState(() => _formError = message);
    } catch (e) {
      if (!mounted) return;

      debugPrint('Unexpected registration error: $e');
      setState(() => _formError = 'An unexpected error occurred.');
    } finally {
      if (mounted) {
        setState(() {
          _isSubmitting = false;
        });
      }
    }
  }

  void _showMessage(String message) {
    if (!mounted) return;

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message)),
    );
  }

  Widget _stepLabel(String number, String title) {
    return Row(
      children: [
        ExcludeSemantics(
          child: Container(
            width: 32,
            height: 32,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: context.colors.primaryContainer,
              shape: BoxShape.circle,
            ),
            child: Text(
              number,
              style: context.text.titleSmall?.copyWith(
                color: context.colors.onPrimaryContainer,
              ),
            ),
          ),
        ),
        const SizedBox(width: Space.sm + 4),
        Semantics(
          header: true,
          label: 'Step $number: $title',
          excludeSemantics: true,
          child: Text(title, style: context.text.titleLarge),
        ),
      ],
    );
  }

  Widget _photoArea() {
    final hasError = _photoError != null;
    final borderColor = hasError
        ? context.colors.error
        : (_selectedImage != null
        ? context.colors.outlineVariant
        : context.colors.outline);

    return Semantics(
      button: true,
      label: _selectedImage == null
          ? 'Add a photo of the item'
          : 'Change the photo',
      excludeSemantics: true,
      child: Material(
        color: context.colors.surfaceContainer,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(Radii.lg),
          side: BorderSide(color: borderColor, width: 1.5),
        ),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: _isSubmitting ? null : _showImageOptions,
          child: SizedBox(
            height: 240,
            width: double.infinity,
            child: _selectedImage != null
                ? Stack(
              fit: StackFit.expand,
              children: [
                Image.file(
                  _selectedImage!,
                  fit: BoxFit.contain,
                  errorBuilder: (context, error, stackTrace) {
                    return Icon(
                      Icons.broken_image_outlined,
                      size: 56,
                      color: context.colors.onSurfaceVariant,
                    );
                  },
                ),
                Positioned(
                  right: Space.sm + 4,
                  bottom: Space.sm + 4,
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: Space.sm + 4,
                      vertical: Space.sm,
                    ),
                    decoration: BoxDecoration(
                      color: context.colors.surfaceContainer,
                      borderRadius: BorderRadius.circular(Radii.sm),
                      border: Border.all(color: context.colors.outline),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          Icons.edit_outlined,
                          size: 20,
                          color: context.colors.primary,
                        ),
                        const SizedBox(width: Space.xs + 2),
                        Text(
                          'Change',
                          style: context.text.labelLarge?.copyWith(
                            color: context.colors.primary,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            )
                : Column(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(
                  Icons.add_a_photo_outlined,
                  size: 56,
                  color: context.colors.primary,
                ),
                const SizedBox(height: Space.md),
                Text('Add a photo', style: context.text.titleMedium),
                const SizedBox(height: Space.xs),
                Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: Space.lg,
                  ),
                  child: Text(
                    'Tap to take a photo or choose one',
                    textAlign: TextAlign.center,
                    style: context.text.bodyMedium?.copyWith(
                      color: context.colors.onSurfaceVariant,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Add item'),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(
            Space.lg, Space.sm, Space.lg, Space.xl,
          ),
          child: ReadableWidth(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'Add a clear photo and a name so Memora can '
                      'recognise this item on the camera.',
                  style: context.text.bodyLarge?.copyWith(
                    color: context.colors.onSurfaceVariant,
                  ),
                ),

                const SizedBox(height: Space.lg),

                // ---------------- STEP 1: PHOTO ----------------
                _stepLabel('1', 'Photo'),
                const SizedBox(height: Space.sm + 4),

                _photoArea(),

                if (_photoError != null) ...[
                  const SizedBox(height: Space.sm),
                  Semantics(
                    liveRegion: true,
                    child: Text(
                      _photoError!,
                      style: context.text.bodyMedium?.copyWith(
                        color: context.colors.error,
                      ),
                    ),
                  ),
                ],

                const SizedBox(height: Space.sm + 4),

                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: _isSubmitting ? null : _captureImage,
                        icon: const Icon(Icons.photo_camera_outlined),
                        label: const Text('Camera'),
                      ),
                    ),
                    const SizedBox(width: Space.sm + 4),
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: _isSubmitting ? null : _uploadImage,
                        icon: const Icon(Icons.photo_library_outlined),
                        label: const Text('Gallery'),
                      ),
                    ),
                  ],
                ),

                const SizedBox(height: Space.sm),
                _tip(
                  'Photograph the item on its own, filling most of the '
                      'picture, in good light.',
                ),

                const SizedBox(height: Space.xl),

                // ---------------- STEP 2: NAME ----------------
                _stepLabel('2', 'Name'),
                const SizedBox(height: Space.sm + 4),

                TextField(
                  controller: _nameController,
                  enabled: !_isSubmitting,
                  textCapitalization: TextCapitalization.words,
                  textInputAction: TextInputAction.done,
                  style: context.text.bodyLarge,
                  onChanged: (_) {
                    if (_nameError != null) {
                      setState(() => _nameError = null);
                    }
                  },
                  onSubmitted: (_) {
                    if (!_isSubmitting) _registerObject();
                  },
                  decoration: InputDecoration(
                    labelText: 'Item name',
                    hintText: 'e.g. Keys, Mug, Bag',
                    helperText: 'Use a simple, everyday word. You can ask '
                        'for it by this name later.',
                    helperMaxLines: 2,
                    errorText: _nameError,
                    errorMaxLines: 2,
                    prefixIcon: const Icon(Icons.label_outline),
                  ),
                ),

                const SizedBox(height: Space.xl),

                if (_formError != null) ...[
                  FormErrorBanner(_formError!),
                  const SizedBox(height: Space.md),
                ],

                PrimaryButton(
                  label: 'Add item',
                  busyLabel: 'Adding...',
                  icon: Icons.check_rounded,
                  busy: _isSubmitting,
                  onPressed: _registerObject,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _tip(String text) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        ExcludeSemantics(
          child: Icon(
            Icons.lightbulb_outline,
            size: 20,
            color: context.colors.onSurfaceVariant,
          ),
        ),
        const SizedBox(width: Space.sm),
        Expanded(
          child: Text(
            text,
            style: context.text.bodyMedium?.copyWith(
              color: context.colors.onSurfaceVariant,
            ),
          ),
        ),
      ],
    );
  }
}
