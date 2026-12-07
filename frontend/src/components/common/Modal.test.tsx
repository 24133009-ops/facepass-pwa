import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { Modal } from './Modal';

describe('Modal', () => {
  it('renders title and content when open and locks body scroll', () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <Modal isOpen={true} onClose={onClose} title="Tạo Lớp Mới">
        <p>Nội dung modal</p>
      </Modal>
    );

    expect(screen.getByText('Tạo Lớp Mới')).toBeInTheDocument();
    expect(screen.getByText('Nội dung modal')).toBeInTheDocument();
    expect(document.body.style.overflow).toBe('hidden');

    fireEvent.click(screen.getByLabelText('Đóng'));
    expect(onClose).toHaveBeenCalledTimes(1);

    rerender(
      <Modal isOpen={false} onClose={onClose} title="Tạo Lớp Mới">
        <p>Nội dung modal</p>
      </Modal>
    );
    expect(document.body.style.overflow).toBe('unset');
  });
});
