import { describe, expect, it } from 'vitest';
import { generateAttendanceCsv, sanitizeCsvField } from './csvHelper';

describe('CSV export safety', () => {
  it.each(['=1+1', '+cmd', '-cmd', '@cmd', '\tcmd', '\ncmd'])('escapes formula %s', value => {
    expect(sanitizeCsvField(value)).toBe(`"'${value}"`);
  });
  it('escapes commas/quotes and preserves a BOM', () => {
    const text = generateAttendanceCsv({ classId: 'c', sessionId: 's', className: 'Mock', sessionTime: 'now',
      records: [{ studentId: 's1', fullName: 'Mock,"Name"', email: 's1@example.com', status: 'present', similarity: 95 }] });
    expect(text.startsWith('\ufeff')).toBe(true);
    expect(text).toContain('"Mock,""Name"""');
  });
});
