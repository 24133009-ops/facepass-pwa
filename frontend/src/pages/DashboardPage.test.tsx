import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { DashboardPage } from './DashboardPage';
import { apiService } from '../services/api';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    token: 'test-token',
    teacher: { email: 'giangvien@truong.edu.vn', name: 'Giảng viên Test' },
    logout: vi.fn()
  })
}));

describe('DashboardPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('calculates attendance rate and emails sent even when another class has no sessions yet', async () => {
    vi.spyOn(apiService, 'getClasses').mockResolvedValue([
      {
        classId: 'cls-01',
        name: 'Điện toán đám mây',
        teacherId: 'gv',
        collectionId: 'facepass-cls-01',
        createdAt: '2026-12-01T00:00:00Z'
      },
      {
        classId: 'cls-02',
        name: 'Học máy ứng dụng',
        teacherId: 'gv',
        collectionId: 'facepass-cls-02',
        createdAt: '2026-12-02T00:00:00Z'
      }
    ]);

    vi.spyOn(apiService, 'getStudents').mockImplementation(async (_token, classId) =>
      classId === 'cls-01'
        ? [
            { classId, studentId: 'SV1', fullName: 'A', email: 'a@s.vn', faceIds: [] },
            { classId, studentId: 'SV2', fullName: 'B', email: 'b@s.vn', faceIds: [] }
          ]
        : [{ classId, studentId: 'SV3', fullName: 'C', email: 'c@s.vn', faceIds: [] }]
    );

    vi.spyOn(apiService, 'getClassSessions').mockImplementation(async (_token, classId) =>
      classId === 'cls-01'
        ? [
            {
              sessionId: 'sess-1',
              classId: 'cls-01',
              className: 'Điện toán đám mây',
              startedAt: '2026-12-05T08:00:00Z',
              status: 'confirmed',
              totalStudents: 2,
              presentCount: 1,
              absentCount: 1,
              records: [
                { studentId: 'SV1', fullName: 'A', email: 'a@s.vn', status: 'present', similarity: 95 },
                {
                  studentId: 'SV2',
                  fullName: 'B',
                  email: 'b@s.vn',
                  status: 'absent',
                  similarity: 0,
                  emailStatus: 'sent'
                }
              ]
            }
          ]
        : []
    );

    render(<DashboardPage onNavigateClasses={vi.fn()} onSelectClass={vi.fn()} />);

    const attendanceLabel = await screen.findByText('Tỷ lệ đi học');
    expect(attendanceLabel.parentElement).toHaveTextContent('50%');
    expect(screen.getByText('Email đã gửi').parentElement).toHaveTextContent('1');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('displays an error alert when fetching class history fails', async () => {
    vi.spyOn(apiService, 'getClasses').mockResolvedValue([
      {
        classId: 'cls-01',
        name: 'Điện toán đám mây',
        teacherId: 'gv',
        collectionId: 'facepass-cls-01',
        createdAt: '2026-12-01T00:00:00Z'
      }
    ]);
    vi.spyOn(apiService, 'getStudents').mockResolvedValue([]);
    vi.spyOn(apiService, 'getClassSessions').mockRejectedValue(new Error('HTTP 500'));

    render(<DashboardPage onNavigateClasses={vi.fn()} onSelectClass={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/lịch sử điểm danh lớp Điện toán đám mây/i);
    });
  });
});
