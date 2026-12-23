import type { ConversationService } from '../types/conversation'
import { apiConversationService } from './apiConversationService'
import { mockConversationService } from './mockConversationService'

const useMockApi = import.meta.env.VITE_USE_MOCK_API !== 'false'

export const conversationService: ConversationService = useMockApi ? mockConversationService : apiConversationService
