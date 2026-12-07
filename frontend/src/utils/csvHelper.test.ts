import { describe, it, expect } from 'vitest';
import { sanitizeCsvField, generateAttendanceCsv } from './csvHelper';

describe('csvHelper', () => {
  it('protects against CSV formula injection and escapes quotes', () => {
    expect(sanitizeCsvField('=CMD()')).toBe('"\'=CMD()"');
    expect(sanitizeCsvField('+1+1')).toBe('"\'+1+1"');
    expect(sanitizeCsvField('-2+3')).toBe('"\'-2+3"');
    expect(sanitizeCsvField('@SUM(A1)')).toBe('"\'@SUM(A1)"');
    expect(sanitizeCsvField('Nguyễn "An"')).toBe('"Nguyễn ""An"""');
    expect(sanitizeCsvField(null)).toBe('""');
  });

  it('generates UTF-8 BOM CSV with Vietnamese statuses', () => {
    const csv = generateAttendanceCsv({
      sessionId: 'sess-01',
      classId: 'cls-01',
      className: 'Điện toán đám mây',
      sessionTime: '08:00 07/12/2026',
      records: [
        {
          studentId: '20110001',
          fullName: 'Nguyễn Văn An',
          email: 'an@student.edu.vn',
          status: 'present',
          similarity: 96.4
        },
        {
          studentId: '20110002',
          fullName: '=HYPERLINK("http://evil")',
          email: 'bich@student.edu.vn',
          status: 'absent',
          similarity: 0
        }
      ]
    });

    expect(csv.startsWith('\uFEFF')).toBe(true);
    expect(csv).toContain('"Có mặt","96.4%"');
    expect(csv).toContain('"\'=HYPERLINK(""http://evil"")"');
    expect(csv).toContain('"Vắng mặt","0%"');
  });
});
