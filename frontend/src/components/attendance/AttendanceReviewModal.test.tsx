import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { AttendanceReviewModal } from './AttendanceReviewModal';
import { apiService } from '../../services/api';
import { ScanResult } from '../../types';

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ token: 'test-token' })
}));

const sampleScanResult: ScanResult = {
  sessionId: 'sess-01',
  classId: 'cls-01',
  className: 'Điện toán đám mây',
  scannedAt: '2026-12-07T08:00:00Z',
  summary: {
    totalEnrolled: 2,
    presentCount: 1,
    uncertainCount: 1,
    absentCount: 0,
    unknownCount: 0
  },
  present: [
    {
      studentId: '20110001',
      fullName: 'Nguyễn Văn An',
      email: 'an@student.edu.vn',
      status: 'present',
      similarity: 96.5
    }
  ],
  uncertain: [
    {
      studentId: '20110002',
      fullName: 'Trần Thị Bích',
      email: 'bich@student.edu.vn',
      status: 'uncertain',
      similarity: 84.7
    }
  ],
  absent: [],
  unknowns: []
};

describe('AttendanceReviewModal', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('locks confirmation until uncertain students are categorized, then confirms and warns on failed emails', async () => {
    const confirmSpy = vi.spyOn(apiService, 'confirmAttendance').mockResolvedValue({
      message: 'Đã xác nhận',
      sessionStatus: 'confirmed',
      emailsDispatched: 0,
      emailsFailed: 1
    });

    render(
      <AttendanceReviewModal
        isOpen={true}
        onClose={vi.fn()}
        scanResult={sampleScanResult}
        classId="cls-01"
        onConfirmed={vi.fn()}
      />
    );

    const reviewConfirmBtn = screen.getByRole('button', { name: /Xác Nhận & Gửi Thông Báo/i });
    expect(reviewConfirmBtn).toBeDisabled();
    expect(screen.getByText(/Khóa nút xác nhận:/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Vắng' }));
    expect(reviewConfirmBtn).not.toBeDisabled();

    fireEvent.click(reviewConfirmBtn);
    fireEvent.click(await screen.findByRole('button', { name: /Đồng Ý & Gửi Email Cảnh Báo/i }));

    await waitFor(() => {
      expect(confirmSpy).toHaveBeenCalledTimes(1);
    });
    expect(await screen.findByText(/email gửi thất bại/i)).toBeInTheDocument();
  });
});
