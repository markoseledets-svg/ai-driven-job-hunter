import { useId, useState, type ClipboardEvent, type KeyboardEvent } from 'react';
import { Plus, X } from 'lucide-react';

interface TagListInputProps {
  label: string;
  description: string;
  values: string[];
  onChange: (nextValues: string[]) => void;
  placeholder?: string;
  maxItems?: number;
  maxItemLength?: number;
}

export function TagListInput({
  label,
  description,
  values,
  onChange,
  placeholder = 'Type and press Enter',
  maxItems = 100,
  maxItemLength = 100,
}: TagListInputProps) {
  const inputId = useId();
  const descId = useId();
  const [draft, setDraft] = useState('');

  const addItems = (rawItems: string[]) => {
    const existing = new Set(values.map((item) => item.toLocaleLowerCase()));
    const next = [...values];
    for (const raw of rawItems) {
      if (next.length >= maxItems) {
        break;
      }
      const cleaned = raw.trim().slice(0, maxItemLength);
      if (!cleaned) {
        continue;
      }
      const key = cleaned.toLocaleLowerCase();
      if (existing.has(key)) {
        continue;
      }
      existing.add(key);
      next.push(cleaned);
    }
    if (next.length !== values.length) {
      onChange(next);
    }
  };

  const commitDraft = () => {
    if (!draft.trim()) {
      return;
    }
    addItems(draft.split(','));
    setDraft('');
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) {
      return;
    }
    if (event.key === 'Enter' || event.key === ',') {
      event.preventDefault();
      commitDraft();
    } else if (event.key === 'Backspace' && draft === '' && values.length > 0) {
      onChange(values.slice(0, -1));
    }
  };

  const handlePaste = (event: ClipboardEvent<HTMLInputElement>) => {
    const text = event.clipboardData.getData('text');
    if (text.includes(',') || text.includes('\n')) {
      event.preventDefault();
      addItems(text.split(/[,\n]+/));
      setDraft('');
    }
  };

  const handleRemove = (target: string) => {
    onChange(values.filter((item) => item !== target));
  };

  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={inputId} className="text-xs font-medium text-[#09090B]">
          {label}
        </label>
        <span className="text-[11px] text-[#71717A] tabular-nums">
          {values.length} / {maxItems}
        </span>
      </div>
      <p id={descId} className="text-[11px] text-[#71717A]">
        {description}
      </p>

      <div className="flex gap-2">
        <input
          id={inputId}
          type="text"
          value={draft}
          maxLength={maxItemLength}
          aria-describedby={descId}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
          placeholder={placeholder}
          className="flex-1 min-w-0 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-sm text-[#09090B] placeholder:text-[#A1A1AA] hover:border-[#D4D4D8] focus:border-[#2563EB] transition-colors"
        />
        <button
          type="button"
          onClick={commitDraft}
          disabled={!draft.trim() || values.length >= maxItems}
          className="inline-flex items-center gap-1 rounded-lg border border-[#E4E4E7] bg-white px-2.5 py-1.5 text-xs font-medium text-[#09090B] hover:bg-[#FAFAFA] disabled:opacity-50 transition-colors shrink-0"
        >
          <Plus className="h-3.5 w-3.5 text-[#71717A]" aria-hidden="true" />
          Add
        </button>
      </div>

      {values.length > 0 && (
        <ul className="flex flex-wrap gap-1.5 pt-1">
          {values.map((item) => (
            <li
              key={item}
              className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-[#FAFAFA] pl-2 pr-1 py-0.5 text-xs font-medium text-[#09090B]"
            >
              <span className="max-w-[14rem] truncate">{item}</span>
              <button
                type="button"
                onClick={() => handleRemove(item)}
                aria-label={`Remove ${item}`}
                className="inline-flex h-4 w-4 items-center justify-center rounded text-[#71717A] hover:bg-[#E4E4E7] hover:text-[#09090B] transition-colors"
              >
                <X className="h-3 w-3" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
