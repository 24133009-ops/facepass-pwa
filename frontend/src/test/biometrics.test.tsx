import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { FaceEnrollmentModal } from '../components/enrollment/FaceEnrollmentModal';
import { AttendanceReviewModal } from '../components/attendance/AttendanceReviewModal';
import { apiService } from '../services/api';
import type { CompressedImageResult } from '../utils/imageCompressor';
import type { ScanResult } from '../types';

vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ token: 'synthetic-token' }) }));
vi.mock('../components/camera/CameraCapture', () => ({ CameraCapture: ({ onCapture }: { onCapture: (photo: CompressedImageResult) => void }) =>
  <button onClick={() => onCapture({ blob: new Blob(['synthetic']), dataUrl: 'data:image/jpeg;base64,c3ludGhldGlj',
    width: 400, height: 400, originalWidth: 400, originalHeight: 400, isResolutionLow: false, qualityUsed: .85, sizeBytes: 9 })}>Capture synthetic</button> }));

const scanned: ScanResult = { sessionId: 's', classId: 'c', className: 'Mock class', scannedAt: '2026-12-07T00:00:00Z',
  summary: { totalEnrolled: 1, presentCount: 0, uncertainCount: 1, absentCount: 0, unknownCount: 0 },
  present: [], absent: [], unknowns: [], uncertain: [{ studentId: 'S001', fullName: 'Mock student', email: 's001@example.com',
    status: 'uncertain', similarity: 85 }] };

describe('biometric consent and manual review', () => {
  it('blocks enrollment without explicit consent and two captures', async () => {
    const user = userEvent.setup();
    const process = vi.spyOn(apiService, 'processEnrollment');
    render(<FaceEnrollmentModal isOpen onClose={vi.fn()} onSuccess={vi.fn()} classId="c" student={{ classId: 'c',
      studentId: 'S001', fullName: 'Mock student', email: 's001@example.com', faceIds: [] }} />);
    const submit = screen.getByRole('button', { name: /Hoàn Tất Đăng Ký/ });
    expect(submit).toBeDisabled();
    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByText('Capture synthetic'));
    expect(submit).toBeDisabled();
    await user.click(screen.getByText('Capture synthetic'));
    expect(submit).toBeEnabled();
    await user.click(screen.getByRole('checkbox'));
    expect(submit).toBeDisabled();
    await user.click(submit);
    expect(process).not.toHaveBeenCalled();
  });

  it('requires a manual decision for uncertain, then allows present/absent tabs', async () => {
    const user = userEvent.setup();
    render(<AttendanceReviewModal isOpen onClose={vi.fn()} onConfirmed={vi.fn()} classId="c" scanResult={scanned} />);
    const confirm = screen.getByRole('button', { name: /Xác Nhận & Gửi/ });
    expect(confirm).toBeDisabled();
    expect(screen.getByText('Mock student')).toBeInTheDocument();
    await user.click(screen.getByTitle('Chuyển sang Có mặt'));
    expect(confirm).toBeEnabled();
    await user.click(screen.getByRole('button', { name: /Có mặt.*\(/ }));
    expect(screen.getByText('Mock student')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Vắng mặt.*\(/ }));
    expect(screen.queryByText('Mock student')).not.toBeInTheDocument();
  });

  it('shows suspicious flags and blocks visual approval when photo is missing', () => {
    render(<AttendanceReviewModal isOpen onClose={vi.fn()} onConfirmed={vi.fn()} classId="c" scanResult={{ ...scanned,
      reviewFlags: [{ id: '0:1', photoIndex: 0, reasons: ['ambiguous_identity'], studentIds: ['S001'],
        boundingBox: { Left: .1, Top: .1, Width: .2, Height: .2 } }] }} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Không còn ảnh trong bộ nhớ');
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('sends the explicit visual review acknowledgement after resolving a flagged student', async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(apiService, 'confirmAttendance').mockResolvedValue({
      message: 'Mock confirmed; mail pending', sessionStatus: 'confirmed', emailsDispatched: 0, emailsFailed: 0 });
    render(<AttendanceReviewModal isOpen onClose={vi.fn()} onConfirmed={vi.fn()} classId="c" scanResult={{ ...scanned,
      reviewPhotos: ['data:image/jpeg;base64,c3ludGhldGlj'],
      reviewFlags: [{ id: '0:1', photoIndex: 0, reasons: ['ambiguous_identity'], studentIds: ['S001'],
        boundingBox: { Left: .1, Top: .1, Width: .2, Height: .2 } }] }} />);
    await user.click(screen.getByTitle('Chuyển sang Có mặt'));
    await user.click(screen.getByRole('button', { name: /Xác Nhận & Gửi/ }));
    await user.click(screen.getByRole('button', { name: 'Đồng Ý & Gửi Email Cảnh Báo' }));
    expect(confirm).not.toHaveBeenCalled();
    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByRole('button', { name: 'Đồng Ý & Gửi Email Cảnh Báo' }));
    expect(confirm).toHaveBeenCalledWith('synthetic-token', 'c', 's', [expect.objectContaining({ status: 'present' })], ['0:1']);
  });
});
