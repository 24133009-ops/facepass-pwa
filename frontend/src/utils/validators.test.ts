import { describe, it, expect } from 'vitest';
import { isValidEmail, validateCsvContent } from './validators';

describe('validators', () => {
  it('validates email addresses accurately', () => {
    expect(isValidEmail('giangvien@truong.edu.vn')).toBe(true);
    expect(isValidEmail('  sv.20110001@student.edu.vn  ')).toBe(true);
    expect(isValidEmail('')).toBe(false);
    expect(isValidEmail('khong-hop-le')).toBe(false);
    expect(isValidEmail('user@domain')).toBe(false);
  });

  it('flags invalid CSV rows with exact line numbers', () => {
    const csv = [
      'MSSV,HoTen,Email',
      '20110001,Nguyễn Văn An,an@student.edu.vn',
      '20110002,Trần Thị Bích,email-sai',
      ',Lê Hoàng Cường,cuong@student.edu.vn'
    ].join('\n');

    const result = validateCsvContent(csv);

    expect(result.totalRows).toBe(3);
    expect(result.validRows).toHaveLength(1);
    expect(result.validRows[0].studentId).toBe('20110001');

    expect(result.invalidRows).toHaveLength(2);
    expect(result.invalidRows[0].rowNumber).toBe(3);
    expect(result.invalidRows[0].errors[0]).toContain('không đúng định dạng');
    expect(result.invalidRows[1].rowNumber).toBe(4);
    expect(result.invalidRows[1].errors).toContain('Thiếu MSSV');
  });
});
