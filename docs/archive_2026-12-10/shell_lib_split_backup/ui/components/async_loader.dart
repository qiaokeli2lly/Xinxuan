import 'package:flutter/widgets.dart';

/// 轻量级加载三态，替代引入 Riverpod 的 AsyncValue。
///
/// 用法：controller 持有 `LoadState<T>` 字段，变化时 notifyListeners，
/// UI 用 `AsyncBuilder<T>` 渲染，自动分流 Loading / Success / Failure。
sealed class LoadState<T> {
  const LoadState();

  bool get isLoading => this is Loading<T>;
  bool get isSuccess => this is Success<T>;
  bool get isFailure => this is Failure<T>;
}

class Loading<T> extends LoadState<T> {
  const Loading();
}

class Success<T> extends LoadState<T> {
  final T data;
  const Success(this.data);
}

class Failure<T> extends LoadState<T> {
  final Object error;
  final StackTrace? stackTrace;

  const Failure(this.error, [this.stackTrace]);
}

/// 把 `LoadState<T>` 映射为 Widget。
///
/// - Loading → [loading]（默认 SizedBox.shrink）
/// - Success → [builder]（必须提供）
/// - Failure → [errorBuilder]（默认 SizedBox.shrink）
class AsyncBuilder<T> extends StatelessWidget {
  final LoadState<T> state;
  final Widget Function(BuildContext context, T data) builder;
  final Widget? loading;
  final Widget Function(
    BuildContext context,
    Object error,
    StackTrace? stackTrace,
  )? errorBuilder;

  const AsyncBuilder({
    super.key,
    required this.state,
    required this.builder,
    this.loading,
    this.errorBuilder,
  });

  @override
  Widget build(BuildContext context) {
    return switch (state) {
      Loading<T>() => loading ?? const SizedBox.shrink(),
      Success<T>(:final data) => builder(context, data),
      Failure<T>(:final error, :final stackTrace) =>
        errorBuilder?.call(context, error, stackTrace) ??
            const SizedBox.shrink(),
    };
  }
}