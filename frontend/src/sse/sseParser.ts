export interface ParsedSseFrame {
  id: string | null;
  event: string;
  data: string;
}

/**
 * 增量 SSE 帧解析器，兼容分包、\r\n、注释心跳（: heartbeat）与多行 data。
 */
export class SseStreamParser {
  private buffer = '';

  push(chunk: string): ParsedSseFrame[] {
    this.buffer += chunk.replace(/\r\n/g, '\n');
    const frames: ParsedSseFrame[] = [];

    let boundary = this.buffer.indexOf('\n\n');
    while (boundary !== -1) {
      const rawBlock = this.buffer.slice(0, boundary);
      this.buffer = this.buffer.slice(boundary + 2);
      const frame = this.parseBlock(rawBlock);
      if (frame) {
        frames.push(frame);
      }
      boundary = this.buffer.indexOf('\n\n');
    }

    return frames;
  }

  flush(): ParsedSseFrame[] {
    if (!this.buffer.trim()) {
      this.buffer = '';
      return [];
    }
    const frame = this.parseBlock(this.buffer);
    this.buffer = '';
    return frame ? [frame] : [];
  }

  private parseBlock(block: string): ParsedSseFrame | null {
    const lines = block.split('\n');
    let id: string | null = null;
    let event = 'message';
    const dataLines: string[] = [];

    for (const line of lines) {
      if (!line || line.startsWith(':')) {
        continue;
      }
      const colonIdx = line.indexOf(':');
      const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
      let value = colonIdx === -1 ? '' : line.slice(colonIdx + 1);
      if (value.startsWith(' ')) {
        value = value.slice(1);
      }

      if (field === 'id') {
        id = value;
      } else if (field === 'event') {
        event = value || 'message';
      } else if (field === 'data') {
        dataLines.push(value);
      }
    }

    if (dataLines.length === 0 && id === null && event === 'message') {
      return null;
    }

    return {
      id,
      event,
      data: dataLines.join('\n'),
    };
  }
}
