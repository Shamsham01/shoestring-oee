function Icon({ children }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none"
      stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      {children}
    </svg>
  )
}

export function LogoMark() {
  return (
    <svg className="ss-logo" width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="#0F766E" />
      <path d="M8 19.5c2.2-6 5.2-8 8-5.2 1.6 1.6 1.2 4.2-.2 5.7-1.8 1.8-4.2 1.2-5.2-.4" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" />
      <path d="M16.2 14.8c2.4-1.2 4.6-.4 5.6 1.6" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" />
      <circle cx="23" cy="17.2" r="1.35" fill="#fff" />
    </svg>
  )
}

export const IconOperator = () => (
  <Icon><rect x="4" y="5" width="16" height="12" rx="2" /><path d="M8 21h8M12 17v4" /></Icon>
)
export const IconDashboard = () => (
  <Icon><path d="M4 19V10M10 19V5M16 19v-7M22 19V8" /></Icon>
)
export const IconTv = () => (
  <Icon><rect x="3" y="5" width="18" height="12" rx="2" /><path d="M8 21h8M12 17v4" /></Icon>
)
export const IconAdmin = () => (
  <Icon><path d="M4 7h16M4 12h16M4 17h10" /><circle cx="16" cy="7" r="1.4" fill="currentColor" stroke="none" /><circle cx="9" cy="12" r="1.4" fill="currentColor" stroke="none" /><circle cx="14" cy="17" r="1.4" fill="currentColor" stroke="none" /></Icon>
)
export const IconMenu = () => (
  <Icon><path d="M4 7h16M4 12h16M4 17h16" /></Icon>
)
export const IconSearch = () => (
  <Icon><circle cx="11" cy="11" r="6" /><path d="M16 16l4 4" /></Icon>
)
export const IconGrid = () => (
  <Icon><rect x="4" y="4" width="7" height="7" rx="1" /><rect x="13" y="4" width="7" height="7" rx="1" /><rect x="4" y="13" width="7" height="7" rx="1" /><rect x="13" y="13" width="7" height="7" rx="1" /></Icon>
)
export const IconBuilding = () => (
  <Icon><path d="M5 20V6l7-2 7 2v14" /><path d="M9 20v-4h6v4M9 9h.01M12 9h.01M15 9h.01M9 13h.01M12 13h.01M15 13h.01" /></Icon>
)
export const IconList = () => (
  <Icon><path d="M8 7h12M8 12h12M8 17h12" /><circle cx="4.5" cy="7" r="1" fill="currentColor" stroke="none" /><circle cx="4.5" cy="12" r="1" fill="currentColor" stroke="none" /><circle cx="4.5" cy="17" r="1" fill="currentColor" stroke="none" /></Icon>
)
export const IconLayers = () => (
  <Icon><path d="M12 4l8 4-8 4-8-4 8-4zM4 12l8 4 8-4M4 16l8 4 8-4" /></Icon>
)
export const IconBox = () => (
  <Icon><path d="M4 8l8-4 8 4v8l-8 4-8-4V8zM12 12l8-4M12 12v8M12 12L4 8" /></Icon>
)
export const IconTag = () => (
  <Icon><path d="M4 12V5h7l9 9-7 7-9-9z" /><circle cx="8.5" cy="8.5" r="1" fill="currentColor" stroke="none" /></Icon>
)
export const IconPin = () => (
  <Icon><path d="M12 21s6-5.2 6-10a6 6 0 1 0-12 0c0 4.8 6 10 6 10z" /><circle cx="12" cy="11" r="1.6" /></Icon>
)
export const IconStation = () => (
  <Icon><rect x="3" y="5" width="18" height="12" rx="2" /><path d="M8 21h8M12 17v4" /></Icon>
)
export const IconUpload = () => (
  <Icon><path d="M12 16V6M8 9l4-4 4 4M5 19h14" /></Icon>
)
export const IconActivity = () => (
  <Icon><path d="M3 12h4l2-5 4 10 2-5h6" /></Icon>
)
export const IconJobs = () => (
  <Icon><rect x="6" y="4" width="12" height="16" rx="2" /><path d="M9 4.5h6v2H9zM9 11h6M9 15h4" /></Icon>
)
export const IconOrders = () => (
  <Icon><rect x="5" y="4" width="14" height="16" rx="2" /><path d="M8 8h8M8 12h8M8 16h5" /></Icon>
)
export const IconCalendar = () => (
  <Icon><rect x="4" y="5" width="16" height="15" rx="2" /><path d="M4 9h16M8 3v4M16 3v4" /></Icon>
)
export const IconBarcode = () => (
  <Icon><path d="M4 6v12M7.5 6v12M11 6v12M14 6v9M17 6v12M20 6v12" /></Icon>
)
export const IconSwap = () => (
  <Icon><path d="M7 7h11M15 4l3 3-3 3M17 17H6M9 14l-3 3 3 3" /></Icon>
)
export const IconChevron = () => (
  <Icon><path d="M9 6l6 6-6 6" /></Icon>
)
export const IconPlay = () => (
  <Icon><circle cx="12" cy="12" r="8" /><path d="M10.5 9.2l4.2 2.8-4.2 2.8z" /></Icon>
)
export const IconPause = () => (
  <Icon><circle cx="12" cy="12" r="8" /><path d="M10 9v6M14 9v6" /></Icon>
)
export const IconCheck = () => (
  <Icon><circle cx="12" cy="12" r="8" /><path d="M8.5 12.2l2.4 2.4 4.6-5" /></Icon>
)
export const IconInfo = () => (
  <Icon><circle cx="12" cy="12" r="8" /><path d="M12 11v4.5M12 8.2h.01" /></Icon>
)
export const IconShield = () => (
  <Icon><path d="M12 3l7 3v6c0 4.2-2.8 7.2-7 8.5C7.8 19.2 5 16.2 5 12V6l7-3z" /></Icon>
)
export const IconUsers = () => (
  <Icon><circle cx="9" cy="9" r="3" /><path d="M4 19c.6-2.6 2.6-4 5-4s4.4 1.4 5 4" /><circle cx="17" cy="9" r="2.2" /><path d="M16 15.2c1.8.2 3.2 1.2 3.8 3.3" /></Icon>
)
export const IconGroups = () => (
  <Icon><circle cx="8" cy="9" r="2.4" /><circle cx="16" cy="9" r="2.4" /><path d="M3.5 18.5c.5-2.2 2.2-3.5 4.5-3.5s4 1.3 4.5 3.5M12 15.2c.8-.2 1.7-.2 2.6 0 1.8.3 3.1 1.5 3.6 3.3" /></Icon>
)

export const SIDE_ICONS = {
  grid: IconGrid,
  building: IconBuilding,
  list: IconList,
  layers: IconLayers,
  box: IconBox,
  tag: IconTag,
  pin: IconPin,
  station: IconStation,
  upload: IconUpload,
  activity: IconActivity,
  jobs: IconJobs,
  orders: IconOrders,
  calendar: IconCalendar,
  shield: IconShield,
  users: IconUsers,
  groups: IconGroups,
}
