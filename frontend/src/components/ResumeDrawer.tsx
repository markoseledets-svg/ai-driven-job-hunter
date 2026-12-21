import { useEffect, useRef } from 'react';
import { MapPin, X } from 'lucide-react';

import { PUBLIC_RESUME } from '../api/demo';

interface ResumeDrawerProps {
  open: boolean;
  onClose: () => void;
}

export function ResumeDrawer({ open, onClose }: ResumeDrawerProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }

    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || 'closedBy' in HTMLDialogElement.prototype) {
      return;
    }

    const isOutside = (event: PointerEvent) => {
      const rect = dialog.getBoundingClientRect();
      return (
        event.clientX < rect.left ||
        event.clientX > rect.right ||
        event.clientY < rect.top ||
        event.clientY > rect.bottom
      );
    };

    let pressedOutside = false;
    const handlePointerDown = (event: PointerEvent) => {
      pressedOutside = isOutside(event);
    };
    const handlePointerUp = (event: PointerEvent) => {
      if (pressedOutside && isOutside(event)) {
        dialog.close();
      }
      pressedOutside = false;
    };

    dialog.addEventListener('pointerdown', handlePointerDown);
    dialog.addEventListener('pointerup', handlePointerUp);
    return () => {
      dialog.removeEventListener('pointerdown', handlePointerDown);
      dialog.removeEventListener('pointerup', handlePointerUp);
    };
  }, []);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="public-resume-title"
      onClose={onClose}
      className="resume-drawer"
      {...({ closedby: 'any' } as Record<string, string>)}
    >
      <div className="flex items-start justify-between gap-4 border-b border-[#E4E4E7] px-5 py-4">
        <div>
          <h1
            id="public-resume-title"
            className="text-base font-semibold tracking-tight text-[#09090B]"
          >
            {PUBLIC_RESUME.name}
          </h1>
          <p className="text-xs font-medium text-[#52525B] mt-0.5">
            {PUBLIC_RESUME.headline}
          </p>
        </div>

        <button
          type="button"
          onClick={() => dialogRef.current?.close()}
          aria-label="Close public resume drawer"
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[#E4E4E7] bg-white text-[#52525B] hover:bg-[#FAFAFA] hover:text-[#09090B] transition-colors shrink-0"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto px-5 py-5 space-y-5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-[#71717A]">
          <span className="inline-flex items-center gap-1">
            <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
            {PUBLIC_RESUME.location}
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 text-[11px] font-medium text-[#09090B]">
            <span
              className="h-1.5 w-1.5 rounded-full bg-[#16A34A]"
              aria-hidden="true"
            />
            {PUBLIC_RESUME.availability}
          </span>
        </div>

        <div>
          <h2 className="text-xs font-semibold uppercase tracking-wide text-[#71717A] mb-1.5">
            Summary
          </h2>
          <p className="text-sm leading-relaxed text-[#27272A]">
            {PUBLIC_RESUME.summary}
          </p>
        </div>

        <div>
          <h2 className="text-xs font-semibold uppercase tracking-wide text-[#71717A] mb-2">
            Core Stack
          </h2>
          <ul className="flex flex-wrap gap-1.5">
            {PUBLIC_RESUME.coreSkills.map((skill) => (
              <li
                key={skill}
                className="rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-1 text-xs font-medium text-[#09090B]"
              >
                {skill}
              </li>
            ))}
          </ul>
        </div>

        <div>
          <h2 className="text-xs font-semibold uppercase tracking-wide text-[#71717A] mb-2">
            Selected Highlights
          </h2>
          <ul className="space-y-2 text-sm leading-relaxed text-[#27272A] list-disc pl-4">
            {PUBLIC_RESUME.experienceHighlights.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>

        <div>
          <h2 className="text-xs font-semibold uppercase tracking-wide text-[#71717A] mb-2">
            Architecture Focus
          </h2>
          <ul className="space-y-1.5 text-sm text-[#27272A] list-disc pl-4">
            {PUBLIC_RESUME.architectureFocus.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      </div>

      <div className="border-t border-[#E4E4E7] bg-[#FAFAFA] px-5 py-3 flex items-center justify-between gap-3">
        <p className="text-[11px] text-[#71717A]">
          Public placeholder summary used for the interactive fit demo.
        </p>
        <button
          type="button"
          onClick={() => dialogRef.current?.close()}
          className="rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-xs font-medium text-[#09090B] hover:bg-[#F4F4F5] transition-colors shrink-0"
        >
          Close
        </button>
      </div>
    </dialog>
  );
}
