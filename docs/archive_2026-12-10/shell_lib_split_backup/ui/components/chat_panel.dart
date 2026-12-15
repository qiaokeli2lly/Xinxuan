import 'package:flutter/material.dart';

import '../../app_state.dart';

const double _panelHeight = 350;
const double _panelBottom = 30;

/// 聊天面板：banner + 消息列表 + 输入行。
class ChatPanel extends StatelessWidget {
  final List<ChatMessage> messages;
  final bool isImporting;
  final void Function(String text) onSend;

  const ChatPanel({
    super.key,
    required this.messages,
    required this.isImporting,
    required this.onSend,
  });

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        // 固定 350 高、距底 30；窗口被滚轮缩小时自动收窄，避免溢出
        final double available = constraints.maxHeight - _panelBottom - 10;
        final double panelHeight = available >= _panelHeight
            ? _panelHeight
            : (available > 100 ? available : 100);
        return Align(
          alignment: Alignment.bottomCenter,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(10, 0, 10, _panelBottom),
            child: SizedBox(
              height: panelHeight,
              width: double.infinity,
              child: Container(
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF0F5), // 浅粉
                  borderRadius: BorderRadius.circular(24),
                ),
                child: Column(
                  children: [
                    if (isImporting) const ImportBanner(),
                    Expanded(
                      child: RepaintBoundary(
                        child: MessageList(messages: messages),
                      ),
                    ),
                    ChatInputRow(onSend: onSend),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}

/// 后台导入时的可爱进度横幅（聊天框顶部）。
class ImportBanner extends StatelessWidget {
  const ImportBanner({super.key});

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.fromLTRB(10, 8, 10, 0),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [Color(0xFFFFE4F0), Color(0xFFE8E4FF)],
        ),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: Colors.white.withValues(alpha: 0.85)),
      ),
      child: const Row(children: [
        SizedBox(
          width: 14,
          height: 14,
          child: CircularProgressIndicator(
            strokeWidth: 2,
            color: Colors.pinkAccent,
          ),
        ),
        SizedBox(width: 8),
        Expanded(
          child: Text(
            '🧠 薇薇安正在努力阅读记忆，请稍候...',
            style: TextStyle(fontSize: 11, color: Colors.black87),
          ),
        ),
      ]),
    );
  }
}

/// 消息列表。
class MessageList extends StatelessWidget {
  final List<ChatMessage> messages;

  const MessageList({super.key, required this.messages});

  @override
  Widget build(BuildContext context) {
    if (messages.isEmpty) {
      return Center(
        child: Text(
          '点我聊聊天吧~',
          style: TextStyle(color: Colors.grey.shade500),
        ),
      );
    }
    return ListView.builder(
      padding: const EdgeInsets.all(10),
      itemCount: messages.length,
      itemBuilder: (context, index) {
        final ChatMessage msg = messages[index];
        return MessageBubble(key: ValueKey(msg), message: msg);
      },
    );
  }
}

/// 单条消息气泡（含 sticker 解析）。
class MessageBubble extends StatelessWidget {
  static final RegExp _stickerPattern = RegExp(r'\[sticker:(.*?)\]');

  final ChatMessage message;

  const MessageBubble({super.key, required this.message});

  @override
  Widget build(BuildContext context) {
    final bool isUser = message.isUser;
    final String? stickerName = isUser
        ? null
        : _stickerPattern.firstMatch(message.text)?.group(1)?.trim();
    final String displayText = isUser
        ? message.text
        : message.text.replaceAll(_stickerPattern, '').trim();
    final TextStyle textStyle = TextStyle(
      color: isUser ? Colors.blue[800] : Colors.grey[800],
    );

    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        constraints: const BoxConstraints(maxWidth: 120),
        decoration: BoxDecoration(
          color: isUser
              ? Colors.blue.shade50
              : Colors.white.withValues(alpha: 0.9),
          borderRadius: BorderRadius.circular(14),
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (displayText.isNotEmpty) Text(displayText, style: textStyle),
            if (stickerName != null && stickerName.isNotEmpty)
              Padding(
                padding: EdgeInsets.only(
                  top: displayText.isNotEmpty ? 6 : 0,
                ),
                child: StickerImage(name: stickerName),
              ),
          ],
        ),
      ),
    );
  }
}

/// 表情包：后端静态目录 /static/stickers/<表情名>.png，加载失败降级为小图标。
class StickerImage extends StatelessWidget {
  final String name;

  const StickerImage({super.key, required this.name});

  @override
  Widget build(BuildContext context) {
    final String url = 'http://127.0.0.1:8010/static/stickers/'
        '${Uri.encodeComponent(name)}.png';
    return Image.network(
      url,
      width: 96,
      height: 96,
      fit: BoxFit.contain,
      errorBuilder: (context, error, stack) => Icon(
        Icons.emoji_emotions_outlined,
        size: 32,
        color: Colors.grey.shade400,
      ),
    );
  }
}

/// 输入行：内部自持 TextEditingController，`dispose` 自清。
class ChatInputRow extends StatefulWidget {
  final void Function(String text) onSend;

  const ChatInputRow({super.key, required this.onSend});

  @override
  State<ChatInputRow> createState() => _ChatInputRowState();
}

class _ChatInputRowState extends State<ChatInputRow> {
  final TextEditingController _input = TextEditingController();

  @override
  void dispose() {
    _input.dispose();
    super.dispose();
  }

  void _send() {
    final text = _input.text;
    if (text.trim().isEmpty) return;
    _input.clear();
    widget.onSend(text);
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 4, 8, 8),
      child: Row(
        children: [
          Expanded(
            child: TextField(
              controller: _input,
              style: const TextStyle(color: Colors.black87),
              decoration: InputDecoration(
                hintText: '和我说说话吧...',
                hintStyle: TextStyle(color: Colors.grey.shade400),
                filled: true,
                fillColor: Colors.white,
                isDense: true,
                contentPadding:
                    const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide.none,
                ),
                focusedBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide.none,
                ),
              ),
              onSubmitted: (_) => _send(),
            ),
          ),
          const SizedBox(width: 6),
          IconButton(
            icon: Icon(Icons.send, color: Colors.pink.shade300),
            onPressed: _send,
          ),
        ],
      ),
    );
  }
}