import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { CameraCapture } from './CameraCapture';

describe('CameraCapture', () => {
  const originalPlay = HTMLMediaElement.prototype.play;

  beforeEach(() => {
    HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    HTMLMediaElement.prototype.play = originalPlay;
  });

  it('shows fallback upload button when camera permission is denied', async () => {
    const deniedErr = new Error('Permission denied');
    deniedErr.name = 'NotAllowedError';
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockRejectedValue(deniedErr)
      }
    });

    render(<CameraCapture onCapture={vi.fn()} />);

    expect(await screen.findByText(/Quyền truy cập Camera đã bị từ chối/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Dùng Phương Án Dự Phòng/i })).toBeInTheDocument();
  });

  it('runs 3-2-1 countdown and allows cancelling before capture', async () => {
    vi.useFakeTimers();
    const stopTrack = vi.fn();
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue({
          getTracks: () => [{ stop: stopTrack }]
        })
      }
    });

    render(<CameraCapture onCapture={vi.fn()} />);

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    const captureBtn = screen.getByRole('button', { name: /Chụp sau 3 giây/i });
    expect(captureBtn).not.toBeDisabled();

    fireEvent.click(captureBtn);
    expect(screen.getByText('3')).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(screen.getByText('2')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Hủy đếm ngược/i }));
    expect(screen.queryByText('2')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Chụp sau 3 giây/i })).toBeInTheDocument();
  });
});
