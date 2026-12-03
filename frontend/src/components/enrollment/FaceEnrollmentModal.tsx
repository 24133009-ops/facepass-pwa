import React, { useState, useRef } from 'react';
import { ShieldCheck, CheckCircle2, AlertCircle, Trash2, Sparkles } from 'lucide-react';
import { StudentItem } from '../../types';
import { apiService } from '../../services/api';
import { useAuth } from '../../context/AuthContext';
import { CompressedImageResult } from '../../utils/imageCompressor';
import { Modal } from '../common/Modal';
import { Button } from '../common/Button';
import { CameraCapture } from '../camera/CameraCapture';
import { ThumbnailImage } from '../common/ThumbnailImage';

interface FaceEnrollmentModalProps {
  isOpen: boolean;
  onClose: () => void;
  student: StudentItem | null;
  classId: string;
  onSuccess: () => void;
}

export const FaceEnrollmentModal: React.FC<FaceEnrollmentModalProps> = ({
  isOpen,
  onClose,
  student,
  classId,
  onSuccess
}) => {
  const { token } = useAuth();

  // Biometric Consent State
  const [consentAgreed, setConsentAgreed] = useState<boolean>(false);
  const [capturedPhotos, setCapturedPhotos] = useState<CompressedImageResult[]>([]);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const operationRef = useRef<string | null>(null);
  const submitLock = useRef(false);
  const activeStep = successMessage ? 3 : consentAgreed ? 2 : 1;

  if (!isOpen || !student) return null;

  const handleCapturePhoto = (result: CompressedImageResult) => {
    if (submitLock.current) return;
    operationRef.current = null;
    setError(null);
    if (capturedPhotos.length >= 3) {
      setError('Đã chụp đủ tối đa 3 ảnh mẫu cho sinh viên');
      return;
    }
    setCapturedPhotos((prev) => prev.length >= 3 ? prev : [...prev, result]);
  };

  const handleRemovePhoto = (index: number) => {
    if (submitLock.current) return;
    operationRef.current = null;
    setCapturedPhotos((prev) => prev.filter((_, i) => i !== index));
    setError(null);
  };

  const handleCompleteEnrollment = async () => {
    if (!token || submitLock.current) return;
    if (!consentAgreed) {
      setError('Bắt buộc phải đồng ý với cam kết sinh trắc học trước khi đăng ký.');
      return;
    }
    if (capturedPhotos.length < 2) {
      setError('Vui lòng chụp tối thiểu 2 góc ảnh khuôn mặt để đảm bảo độ chính xác nhận diện.');
      return;
    }

    submitLock.current = true;
    setIsSubmitting(true);
    setError(null);

    try {
      const consentTimestamp = new Date().toISOString();

      const operationId = operationRef.current ?? crypto.randomUUID();
      operationRef.current = operationId;
      const keys: string[] = [];
      for (const [index, photo] of capturedPhotos.entries()) {
        const { presignedPost, s3Key } = await apiService.getEnrollmentUploadUrl(
          token, classId, student.studentId, operationId, index
        );
        await apiService.uploadToPresignedPost(presignedPost, photo.blob);
        keys.push(s3Key);
      }
      const res = await apiService.processEnrollment(
        token, classId, student.studentId, consentAgreed, consentTimestamp, keys, operationId
      );

      setSuccessMessage(
        res.rawPhotoPurged
          ? `${res.message}. Ảnh gốc đã được xóa khỏi S3.`
          : `${res.message}. Chưa xác minh xóa hết ảnh gốc; cần kiểm tra S3 theo chính sách lưu giữ.`
      );

      setTimeout(() => {
        onSuccess();
        handleClose();
      }, 1500);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Đăng ký khuôn mặt thất bại');
    } finally {
      submitLock.current = false;
      setIsSubmitting(false);
    }
  };

  const handleClose = () => {
    if (submitLock.current) return;
    operationRef.current = null;
    setConsentAgreed(false);
    setCapturedPhotos([]);
    setError(null);
    setSuccessMessage(null);
    onClose();
  };

  return (
    <Modal isOpen={isOpen} onClose={handleClose} closeOnBackdrop={false} title="Đăng Ký Khuôn Mặt Sinh Viên">
      <div className="space-y-4">
        {/* Student Target Banner */}
        <div className="p-3 bg-blue-50 rounded-2xl border border-blue-200 flex items-center justify-between">
          <div>
            <p className="text-xs text-blue-700 font-semibold">Đăng ký sinh trắc học cho:</p>
            <p className="text-sm font-bold text-blue-950">
              {student.fullName} <span className="font-mono text-xs text-blue-700">({student.studentId})</span>
            </p>
          </div>
          <span className="text-xs font-semibold px-2 py-1 bg-white text-blue-700 rounded-lg border border-blue-200">
            {capturedPhotos.length}/3 ảnh
          </span>
        </div>

        {/* Enrollment Progress: consent, capture, completion */}
        <div className="relative grid grid-cols-3 gap-1" aria-label={`Bước ${activeStep} trên 3 của đăng ký khuôn mặt`}>
          <div className="absolute left-[16%] right-[16%] top-4 h-0.5 bg-slate-200" aria-hidden="true" />
          <div
            className={`absolute left-[16%] top-4 h-0.5 bg-gradient-to-r from-blue-600 to-emerald-500 transition-all duration-300 ${
              activeStep === 1 ? 'w-0' : activeStep === 2 ? 'w-[34%]' : 'w-[68%]'
            }`}
            aria-hidden="true"
          />
          {[
            { step: 1, label: 'Đồng ý' },
            { step: 2, label: 'Chụp ảnh' },
            { step: 3, label: 'Hoàn tất' }
          ].map(({ step, label }) => {
            const isComplete = activeStep > step;
            const isActive = activeStep === step;

            return (
              <div key={step} className="relative z-10 flex flex-col items-center gap-1 text-center">
                <span
                  className={`w-8 h-8 rounded-full border-2 flex items-center justify-center text-xs font-black transition-colors ${
                    isComplete || isActive
                      ? 'border-blue-600 bg-blue-600 text-white'
                      : 'border-slate-200 bg-white text-slate-400'
                  }`}
                >
                  {isComplete ? <CheckCircle2 className="w-4 h-4" /> : step}
                </span>
                <span className={`text-[10px] font-semibold ${isActive ? 'text-blue-700' : 'text-slate-500'}`}>
                  {label}
                </span>
              </div>
            );
          })}
        </div>

        {/* Success Alert */}
        {successMessage && (
          <div className="p-4 bg-emerald-50 border border-emerald-200 text-emerald-900 rounded-2xl text-xs flex items-start gap-2.5">
            <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5 animate-scale-in motion-reduce:animate-none" />
            <p className="font-semibold leading-relaxed">{successMessage}</p>
          </div>
        )}

        {/* Error Alert */}
        {error && (
          <div className="p-3 bg-red-50 border border-red-200 text-red-800 rounded-xl text-xs flex items-start gap-2">
            <AlertCircle className="w-4 h-4 text-red-600 shrink-0 mt-0.5" />
            <span className="flex-1">{error}</span>
          </div>
        )}

        {/* Biometric Privacy & Consent Checkbox */}
        <div className="bg-slate-50 p-4 rounded-2xl border border-slate-200 space-y-3">
          <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 uppercase tracking-wide">
            <ShieldCheck className="w-4 h-4 text-blue-600" />
            <span>Cam Kết Đồng Ý Xử Lý Dữ Liệu Sinh Trắc Học</span>
          </div>

          <label className="flex items-start gap-3 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={consentAgreed}
              onChange={(e) => setConsentAgreed(e.target.checked)}
              disabled={isSubmitting}
              className="w-5 h-5 mt-0.5 rounded-md text-blue-600 border-slate-300 focus:ring-blue-500 shrink-0 cursor-pointer"
            />
            <span className="text-xs text-slate-700 leading-relaxed">
              Tôi xác nhận sinh viên <strong>đủ 18 tuổi</strong> (hoặc đã có sự đồng ý của người giám hộ), 
              <strong> tự nguyện đồng ý</strong> cho hệ thống trích xuất và lưu trữ đặc trưng khuôn mặt (vector embedding) 
              để phục vụ điểm danh tự động, và hiểu rõ <strong>có thể yêu cầu xóa dữ liệu khuôn mặt</strong> qua giảng viên. Lịch sử điểm danh được giữ theo chính sách học vụ; đây chưa phải chứng nhận tuân thủ GDPR.
            </span>
          </label>
        </div>

        {/* Photo Gallery Thumbnails (2-3 photos) */}
        {capturedPhotos.length > 0 && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs text-slate-600 font-semibold px-1">
              <span>ẢNH ĐÃ CHỤP ({capturedPhotos.length}/3)</span>
              <span className="text-emerald-600">
                {capturedPhotos.length >= 2 ? 'Đủ điều kiện đăng ký' : 'Cần thêm ít nhất 1 ảnh'}
              </span>
            </div>

            <div className="grid grid-cols-3 gap-2.5">
              {capturedPhotos.map((photo, idx) => (
                <div
                  key={idx}
                  className="relative aspect-[4/5] bg-slate-100 rounded-xl overflow-hidden border border-slate-300 shadow-xs group"
                >
                  <ThumbnailImage
                    src={photo.dataUrl}
                    alt={`Ảnh ${idx + 1}`}
                    className="w-full h-full object-cover"
                  />
                  <div className="absolute top-1 left-1 bg-black/60 text-white text-[10px] font-bold px-1.5 py-0.5 rounded">
                    #{idx + 1}
                  </div>
                  <button
                    type="button"
                    onClick={() => handleRemovePhoto(idx)}
                    title="Xóa ảnh này"
                    className="absolute top-1 right-1 p-1 bg-red-600 text-white rounded-md shadow-md opacity-90 hover:opacity-100 transition-opacity"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Camera Capture Module */}
        {!successMessage && capturedPhotos.length < 3 ? (
          <div className="space-y-2">
            {!consentAgreed && (
              <div className="p-2.5 bg-amber-50 border border-amber-200 rounded-xl text-amber-900 text-xs flex items-center gap-2">
                <AlertCircle className="w-4 h-4 text-amber-600 shrink-0" />
                <span>Vui lòng tích chọn cam kết đồng ý ở trên để mở khóa camera chụp ảnh.</span>
              </div>
            )}

            {consentAgreed && (
              <CameraCapture
                initialFacingMode="user"
                guideType="portrait"
                purpose="enrollment"
                onCapture={handleCapturePhoto}
                isLoading={isSubmitting}
                capturedCount={capturedPhotos.length}
                maxCaptures={3}
              />
            )}
          </div>
        ) : !successMessage && (
          <div className="p-4 bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-2xl text-center text-xs space-y-1">
            <CheckCircle2 className="w-6 h-6 text-emerald-600 mx-auto mb-1" />
            <p className="font-bold text-emerald-950">Đã chụp đủ 3 ảnh góc chụp khác nhau!</p>
            <p>Nhấn nút bên dưới để hoàn tất lưu đặc trưng khuôn mặt.</p>
          </div>
        )}

        {/* Final Registration Action Button */}
        <div className="pt-2 space-y-2">
          <Button
            type="button"
            onClick={handleCompleteEnrollment}
            isLoading={isSubmitting}
            disabled={!consentAgreed || capturedPhotos.length < 2}
            size="lg"
            className="shadow-md shadow-blue-600/20"
          >
            <Sparkles className="w-5 h-5 mr-1.5" />
            <span>Hoàn Tất Đăng Ký Khuôn Mặt</span>
          </Button>

          <Button
            type="button"
            variant="outline"
            onClick={handleClose}
            disabled={isSubmitting}
            size="lg"
          >
            Đóng
          </Button>
        </div>
      </div>
    </Modal>
  );
};
