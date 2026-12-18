export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
    >
      <path d="M2 3h20l-2 3H5l-1-1.5zM6 8h13l-2 3H8zM9 13h7l-2 3h-3z" />
      <circle cx="12.5" cy="20" r="1.5" />
    </svg>
  );
}

export function Wordmark() {
  return (
    <>
      <LogoMark size={26} />
      <span>Sift</span>
    </>
  );
}
