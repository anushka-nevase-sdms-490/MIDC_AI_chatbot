import React, { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';

interface Message {
  role: 'user' | 'assistant';
  content: string;
  timestamp: Date;
  messageId?: string;
  audio?: string;
  midc_link?: string;
}

const ChatWidget: React.FC = () => {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [inputMessage, setInputMessage] = useState('');
  const [isTyping, setIsTyping] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [language, setLanguage] = useState('en');
  const [showLanguageSelect, setShowLanguageSelect] = useState(true);
  const [zones, setZones] = useState<string[]>([]);
  const [selectedZone, setSelectedZone] = useState('');
  const [showCallbackPopup, setShowCallbackPopup] = useState(false);
  const [callbackName, setCallbackName] = useState('');
  const [callbackPhone, setCallbackPhone] = useState('');
  const [callbackMessage, setCallbackMessage] = useState('');
  const [showFeedbackPopup, setShowFeedbackPopup] = useState(false);
  const [feedbackMessageId, setFeedbackMessageId] = useState('');
  const [userName, setUserName] = useState('');
  const [userPhone, setUserPhone] = useState('');
  const [isRecording, setIsRecording] = useState(false);
  const [isPlayingAudio, setIsPlayingAudio] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const recognitionRef = useRef<any>(null);

  const API_URL = 'http://localhost:5000';
  const TOLL_FREE_NUMBER = '1800-123-4567';

  const languages = [
    { code: 'en', label: 'English', flag: '🇬🇧' },
    { code: 'hi', label: 'हिंदी', flag: '🇮🇳' },
    { code: 'mr', label: 'मराठी', flag: '🇮🇳' }
  ];

  const quickActions = [
    { label: '🏗 Apply for Plot', prompt: 'How do I apply for a plot in MIDC Pune?' },
    { label: '📄 Document Checklist', prompt: 'What documents are required for land allotment?' },
    { label: '💰 Subsidies', prompt: 'What subsidies does MIDC Pune offer?' },
    { label: '🏭 Industrial Zones', prompt: 'Which industrial zones are available in Pune?' },
  ];

  useEffect(() => {
    fetch(`${API_URL}/api/zones`)
      .then(res => res.json())
      .then(data => {
        if (data.zones && Array.isArray(data.zones)) {
          setZones(data.zones);
        }
      })
      .catch(() => console.log('Zones fetch error'));

    if ('webkitSpeechRecognition' in window || 'SpeechRecognition' in window) {
      const SpeechRecognition = (window as any).webkitSpeechRecognition || (window as any).SpeechRecognition;
      recognitionRef.current = new SpeechRecognition();
      recognitionRef.current.continuous = false;
      recognitionRef.current.interimResults = true;
      recognitionRef.current.lang = language === 'en' ? 'en-US' : language === 'hi' ? 'hi-IN' : 'mr-IN';

      recognitionRef.current.onresult = (event: any) => {
        let transcript = '';
        for (let i = event.resultIndex; i < event.results.length; i++) {
          transcript += event.results[i][0].transcript;
        }
        setInputMessage(transcript);
      };

      recognitionRef.current.onend = () => {
        setIsRecording(false);
        if (inputMessage.trim()) {
          setTimeout(handleSendMessage, 300);
        }
      };
    }
  }, [language]);

  useEffect(() => {
    if (messagesEndRef.current) {
      messagesEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages]);

  useEffect(() => {
    const lastMessage = messages[messages.length - 1];
    if (lastMessage?.audio && lastMessage.role === 'assistant' && !isPlayingAudio) {
      playAudio(lastMessage.audio);
    }
  }, [messages]);

  const playAudio = (audioBase64: string) => {
    try {
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current = null;
      }
      const audio = new Audio(`data:audio/mp3;base64,${audioBase64}`);
      audioRef.current = audio;
      setIsPlayingAudio(true);
      audio.play().catch(() => setIsPlayingAudio(false));
      audio.onended = () => { setIsPlayingAudio(false); audioRef.current = null; };
    } catch (e) {
      console.log('Audio error:', e);
      setIsPlayingAudio(false);
    }
  };

  const stopAudio = () => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
      setIsPlayingAudio(false);
    }
  };

  const toggleVoiceInput = () => {
    if (!recognitionRef.current) {
      alert('Voice input is not supported. Please use Chrome.');
      return;
    }
    if (isRecording) {
      recognitionRef.current.stop();
      setIsRecording(false);
    } else {
      try {
        recognitionRef.current.start();
        setIsRecording(true);
        setInputMessage('');
      } catch (e) {
        console.log('Voice start error:', e);
      }
    }
  };

  const handleSendMessage = async () => {
    if (!inputMessage.trim() && selectedFiles.length === 0) return;

    const userMessage = inputMessage.trim();
    if (userMessage) {
      setMessages(prev => [...prev, { 
        role: 'user', 
        content: userMessage, 
        timestamp: new Date(),
        messageId: `msg_${Date.now()}`
      }]);
    }

    setInputMessage('');
    setIsTyping(true);
    setShowLanguageSelect(false);

    try {
      if (selectedFiles.length > 0) {
        for (const file of selectedFiles) {
          const formData = new FormData();
          formData.append('pdf', file);
          const uploadRes = await fetch(`${API_URL}/api/upload_pdf`, { method: 'POST', body: formData });
          const uploadData = await uploadRes.json();
          if (uploadData.status === 'success') {
            setMessages(prev => [...prev, { 
              role: 'assistant', 
              content: `✅ Uploaded: ${file.name} (${uploadData.characters} characters)`, 
              timestamp: new Date() 
            }]);
          }
        }
        setSelectedFiles([]);
      }

      const response = await fetch(`${API_URL}/api/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          message: userMessage || 'Please analyze the uploaded document.',
          language: language,
          zone: selectedZone
        }),
      });

      const data = await response.json();
      if (data.response) {
        const messageId = `msg_${Date.now()}`;
        setMessages(prev => [...prev, { 
          role: 'assistant', 
          content: data.response,
          timestamp: new Date(),
          messageId: messageId,
          audio: data.audio || undefined,
          midc_link: data.midc_link || undefined
        }]);
      } else if (data.error) {
        setMessages(prev => [...prev, { 
          role: 'assistant', 
          content: `❌ ${data.error}`,
          timestamp: new Date()
        }]);
      }
    } catch (error) {
      setMessages(prev => [...prev, { 
        role: 'assistant', 
        content: '⚠️ Could not connect to server.',
        timestamp: new Date()
      }]);
    } finally {
      setIsTyping(false);
    }
  };

  const handleFeedback = async (messageId: string, feedbackType: 'thumbs_up' | 'thumbs_down') => {
    if (feedbackType === 'thumbs_down') {
      setFeedbackMessageId(messageId);
      setShowFeedbackPopup(true);
    } else {
      await fetch(`${API_URL}/api/feedback`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          message_id: messageId,
          feedback_type: feedbackType
        }),
      });
    }
  };

  const handleFeedbackSubmit = async () => {
    if (!userName.trim() || !userPhone.trim()) {
      alert('Please enter your name and phone number for personal assistance.');
      return;
    }

    await fetch(`${API_URL}/api/feedback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        message_id: feedbackMessageId,
        feedback_type: 'thumbs_down',
        user_details: { name: userName, phone: userPhone }
      }),
    });

    setShowFeedbackPopup(false);
    setUserName('');
    setUserPhone('');
    alert('Thank you! Our team will contact you shortly.');
  };

  const handleCallbackSubmit = async () => {
    if (!callbackName.trim() || !callbackPhone.trim()) {
      alert('Please enter your name and phone number.');
      return;
    }

    try {
      const response = await fetch(`${API_URL}/api/callback`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: callbackName.trim(),
          phone: callbackPhone.trim(),
          message: callbackMessage.trim()
        }),
      });
      const data = await response.json();
      if (data.status === 'success') {
        alert(data.message);
        setShowCallbackPopup(false);
        setCallbackName('');
        setCallbackPhone('');
        setCallbackMessage('');
      } else {
        alert(data.error || 'Failed to submit callback request.');
      }
    } catch (error) {
      alert('Failed to submit callback request.');
    }
  };

  const handleExportPDF = () => {
    const chatContent = messages
      .filter(m => m.role === 'assistant' && !m.content.includes('Uploaded:'))
      .map((m, i) => {
        let text = `Q${i+1}: ${m.content}`;
        if (m.midc_link) {
          text += `\n🔗 Learn more: ${m.midc_link}`;
        }
        return text;
      })
      .join('\n\n---\n\n');

    const html = `
      <html>
        <head><title>MIDC AI Saarthi - Chat Guide</title></head>
        <body style="font-family: Arial, sans-serif; max-width: 800px; margin: 40px auto; padding: 20px;">
          <div style="border-bottom: 3px solid #005BAC; padding-bottom: 10px; margin-bottom: 20px;">
            <h1 style="color: #005BAC;">🏭 MIDC AI Saarthi</h1>
            <p style="color: #666;">Assistant Guide - Generated on ${new Date().toLocaleString()}</p>
          </div>
          <div style="white-space: pre-wrap; font-size: 14px; line-height: 1.6;">${chatContent}</div>
          <div style="margin-top: 30px; padding-top: 20px; border-top: 1px solid #ddd; font-size: 12px; color: #666;">
            <p>📞 For personal assistance: ${TOLL_FREE_NUMBER}</p>
            <p>🔗 Learn more: https://www.midcindia.org/en/pune-division</p>
          </div>
        </body>
      </html>
    `;

    const blob = new Blob([html], { type: 'text/html' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `midc_saarthi_guide_${Date.now()}.html`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSendMessage(); }
  };

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files) { setSelectedFiles(Array.from(files)); }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const files = Array.from(e.dataTransfer.files);
    const pdfFiles = files.filter(f => f.type === 'application/pdf');
    if (pdfFiles.length > 0) { setSelectedFiles(prev => [...prev, ...pdfFiles]); }
  };

  return (
    <>
      {!isOpen && (
        <motion.button
          initial={{ scale: 0 }}
          animate={{ scale: 1 }}
          whileHover={{ scale: 1.1 }}
          className="fixed bottom-6 right-6 w-16 h-16 bg-[#005BAC] text-white rounded-full shadow-2xl flex items-center justify-center z-50 hover:shadow-xl transition-all"
          onClick={() => setIsOpen(true)}
        >
          <svg className="w-8 h-8" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M12 2C6.48 2 2 6.48 2 12c0 1.84.52 3.57 1.45 5.06L2 22l4.94-1.45A9.98 9.98 0 0012 22c5.52 0 10-4.48 10-10S17.52 2 12 2z" />
          </svg>
        </motion.button>
      )}

      <AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ scale: 0.8, opacity: 0, y: 20 }}
            animate={{ scale: 1, opacity: 1, y: 0 }}
            exit={{ scale: 0.8, opacity: 0, y: 20 }}
            transition={{ type: 'spring', damping: 20 }}
            className="fixed bottom-6 right-6 w-full md:w-[450px] h-[650px] bg-white rounded-3xl shadow-2xl z-50 flex flex-col overflow-hidden border border-gray-200"
          >
            {/* Header */}
            <div className="bg-[#1a1a2e] text-white p-4 flex items-center justify-between">
              <div>
                <h2 className="font-semibold text-lg">MIDC AI Saarthi</h2>
                <div className="flex items-center gap-2 text-xs">
                  <span className="w-2 h-2 bg-green-400 rounded-full animate-pulse"></span>
                  <span className="text-green-400">Online</span>
                  <span className="text-gray-400">•</span>
                  <span className="text-gray-300">Pune Division</span>
                </div>
              </div>
              <div className="flex items-center gap-1">
                <button 
                  onClick={() => setShowCallbackPopup(true)}
                  className="hover:bg-white/10 p-2 rounded-lg transition-colors text-green-400"
                  title="Request Callback"
                >
                  <svg className="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M22 16.92v3a2 2 0 01-2.18 2 19.79 19.79 0 01-8.63-3.07 19.5 19.5 0 01-6-6 19.79 19.79 0 01-3.07-8.67A2 2 0 014.11 2h3a2 2 0 012 1.72c.127.96.361 1.903.7 2.81a2 2 0 01-.45 2.11L8.09 9.91a16 16 0 006 6l1.27-1.27a2 2 0 012.11-.45c.907.339 1.85.573 2.81.7A2 2 0 0122 16.92z" />
                  </svg>
                </button>
                <button 
                  onClick={handleExportPDF}
                  className="hover:bg-white/10 p-2 rounded-lg transition-colors"
                  title="Export as PDF"
                >
                  <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M14 3v4a1 1 0 001 1h4" />
                    <path d="M17 21H7a2 2 0 01-2-2V5a2 2 0 012-2h7l5 5v11a2 2 0 01-2 2z" />
                  </svg>
                </button>
                {isPlayingAudio && (
                  <button onClick={stopAudio} className="hover:bg-white/10 p-2 rounded-lg transition-colors text-red-400" title="Stop audio">
                    <svg className="w-4 h-4" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4" height="16" /><rect x="14" y="4" width="4" height="16" /></svg>
                  </button>
                )}
                <button onClick={() => { setMessages([]); setSelectedFiles([]); setShowLanguageSelect(true); }} className="hover:bg-white/10 p-2 rounded-lg transition-colors" title="New Chat">
                  <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 5v14M5 12h14" /></svg>
                </button>
                <button onClick={() => { setIsOpen(false); stopAudio(); }} className="hover:bg-white/10 p-2 rounded-lg transition-colors">
                  <svg className="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M18 6L6 18M6 6l12 12" /></svg>
                </button>
              </div>
            </div>

            {/* Language Selection */}
            {showLanguageSelect && messages.length === 0 ? (
              <div className="flex-1 flex flex-col items-center justify-center p-8 bg-gradient-to-b from-[#E8F3FF] to-white">
                <div className="text-center mb-6">
                  <div className="w-24 h-24 bg-[#005BAC] rounded-2xl flex items-center justify-center mx-auto mb-4 shadow-lg">
                    <svg className="w-14 h-14 text-white" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
                    </svg>
                  </div>
                  <h2 className="text-2xl font-bold text-[#005BAC]">MIDC AI Saarthi</h2>
                  <p className="text-gray-500 text-sm">Maharashtra Industrial Development Corporation</p>
                  <p className="text-gray-400 text-xs mt-1">🏭 Pune Division</p>
                </div>

                <div className="w-full max-w-xs mb-4">
                  <select
                    value={selectedZone}
                    onChange={(e) => setSelectedZone(e.target.value)}
                    className="w-full p-3 bg-white border-2 border-gray-200 rounded-xl focus:border-[#005BAC] focus:outline-none text-sm"
                  >
                    <option value="">Select your industrial zone</option>
                    {zones.map((zone, i) => (
                      <option key={i} value={zone}>{zone}</option>
                    ))}
                  </select>
                </div>

                <p className="text-gray-500 text-sm mb-3">Select your preferred language</p>
                <div className="grid grid-cols-1 gap-2 w-full max-w-xs">
                  {languages.map((lang) => (
                    <button
                      key={lang.code}
                      onClick={() => { setLanguage(lang.code); setShowLanguageSelect(false); }}
                      className="flex items-center justify-center gap-3 p-3 bg-white rounded-xl border-2 border-gray-200 hover:border-[#005BAC] transition-all shadow-sm hover:shadow-md"
                    >
                      <span className="text-xl">{lang.flag}</span>
                      <span className="font-medium text-gray-800">{lang.label}</span>
                    </button>
                  ))}
                </div>
                <p className="text-xs text-gray-400 mt-4">📄 Upload PDF • 🎤 Voice input • 🔊 Voice output</p>
                <p className="text-xs text-gray-400 mt-1">📞 Toll Free: {TOLL_FREE_NUMBER}</p>
              </div>
            ) : (
              <>
                {/* Messages */}
                <div className="flex-1 overflow-y-auto p-4 bg-gradient-to-b from-[#E8F3FF]/30 to-white" onDrop={handleDrop} onDragOver={(e) => e.preventDefault()}>
                  {messages.length === 0 ? (
                    <div className="flex flex-col items-center justify-center h-full text-center">
                      <div className="w-16 h-16 bg-[#005BAC] rounded-2xl flex items-center justify-center mb-3 shadow-lg">
                        <svg className="w-8 h-8 text-white" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                          <path d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
                        </svg>
                      </div>
                      <h3 className="text-lg font-semibold text-[#005BAC]">MIDC AI Saarthi</h3>
                      <p className="text-gray-500 text-sm max-w-xs mt-1">Ask me about land allotment, subsidies, compliance, and industrial zones in Pune.</p>
                      <div className="grid grid-cols-2 gap-2 w-full max-w-sm mt-3">
                        {quickActions.map((action, i) => (
                          <button key={i} onClick={() => { setInputMessage(action.prompt); setTimeout(handleSendMessage, 100); }} className="p-2 bg-white rounded-xl border border-gray-200 hover:border-[#005BAC] transition-all shadow-sm hover:shadow-md text-xs font-medium text-gray-700">
                            {action.label}
                          </button>
                        ))}
                      </div>
                      <div className="mt-3 text-xs text-gray-400">📄 Drag & drop PDF • 🎤 Click mic to speak</div>
                      <div className="mt-1 text-xs text-gray-400">📞 Toll Free: {TOLL_FREE_NUMBER}</div>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {messages.map((msg, i) => (
                        <div key={i}>
                          <div className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                            <div className={`max-w-[85%] rounded-2xl px-4 py-3 ${msg.role === 'user' ? 'bg-[#005BAC] text-white rounded-br-none' : 'bg-white border border-gray-200 text-gray-800 rounded-bl-none'}`}>
                              <div className="whitespace-pre-wrap text-sm" dangerouslySetInnerHTML={{ __html: msg.content.replace(/\n/g, '<br/>') }} />
                              {msg.midc_link && (
                                <div className="mt-2 text-xs">
                                  <a href={msg.midc_link} target="_blank" rel="noopener noreferrer" className="text-[#005BAC] hover:underline">
                                    🔗 Learn more
                                  </a>
                                </div>
                              )}
                              {msg.role === 'assistant' && msg.audio && (
                                <button onClick={() => playAudio(msg.audio!)} className="mt-1 text-xs text-[#005BAC] hover:underline flex items-center gap-1">
                                  🔊 Listen
                                </button>
                              )}
                            </div>
                          </div>
                          {msg.role === 'assistant' && msg.messageId && !msg.content.includes('Uploaded:') && !msg.content.includes('⚠️') && (
                            <div className="flex items-center gap-3 mt-1 ml-2">
                              <button onClick={() => handleFeedback(msg.messageId!, 'thumbs_up')} className="text-sm text-gray-400 hover:text-green-500 transition-colors">
                                👍
                              </button>
                              <button onClick={() => handleFeedback(msg.messageId!, 'thumbs_down')} className="text-sm text-gray-400 hover:text-red-500 transition-colors">
                                👎
                              </button>
                              <span className="text-xs text-gray-400">| Was this helpful?</span>
                            </div>
                          )}
                        </div>
                      ))}
                      {isTyping && (
                        <div className="flex justify-start">
                          <div className="bg-white border border-gray-200 rounded-2xl px-4 py-3">
                            <div className="flex gap-1">
                              <span className="w-2 h-2 bg-gray-400 rounded-full animate-bounce"></span>
                              <span className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '200ms' }}></span>
                              <span className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '400ms' }}></span>
                            </div>
                          </div>
                        </div>
                      )}
                      <div ref={messagesEndRef} />
                    </div>
                  )}
                </div>

                {/* Zone Selector */}
                {messages.length > 0 && (
                  <div className="px-4 py-1 bg-gray-50 border-t border-gray-200 flex items-center gap-2">
                    <span className="text-xs text-gray-500">📍 Zone:</span>
                    <select
                      value={selectedZone}
                      onChange={(e) => setSelectedZone(e.target.value)}
                      className="text-xs p-1 bg-white border border-gray-200 rounded-lg focus:border-[#005BAC] focus:outline-none"
                    >
                      <option value="">All Pune</option>
                      {zones.map((zone, i) => (
                        <option key={i} value={zone}>{zone}</option>
                      ))}
                    </select>
                    <span className="text-xs text-gray-400 ml-auto">📞 Toll Free: {TOLL_FREE_NUMBER}</span>
                  </div>
                )}

                {/* File attachments */}
                {selectedFiles.length > 0 && (
                  <div className="px-4 py-2 bg-gray-50 border-t border-gray-200">
                    <div className="flex flex-wrap gap-2">
                      {selectedFiles.map((file, i) => (
                        <span key={i} className="inline-flex items-center gap-1 px-2 py-1 bg-white border border-gray-200 rounded-lg text-xs">
                          📄 {file.name}
                          <button onClick={() => setSelectedFiles(selectedFiles.filter((_, idx) => idx !== i))} className="text-gray-400 hover:text-red-500">×</button>
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {/* Input */}
                <div className="border-t border-gray-200 p-3 bg-white">
                  <div className="flex items-center gap-2">
                    <input type="text" value={inputMessage} onChange={(e) => setInputMessage(e.target.value)} onKeyPress={handleKeyPress} placeholder={isRecording ? "🎤 Listening..." : "Ask about MIDC Pune..."} className={`flex-1 px-4 py-2.5 border rounded-2xl focus:outline-none focus:ring-2 transition-all text-sm ${isRecording ? 'bg-red-50 border-red-300 focus:border-red-500 focus:ring-red-200' : 'bg-gray-50 border-gray-200 focus:border-[#005BAC] focus:ring-[#005BAC]/20'}`} disabled={isRecording} />
                    <button onClick={toggleVoiceInput} className={`p-2.5 rounded-2xl transition-all ${isRecording ? 'bg-red-500 text-white animate-pulse' : 'text-gray-500 hover:text-[#005BAC] hover:bg-gray-50'}`} title={isRecording ? "Stop recording" : "Voice input"}>
                      <svg className="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 1v4M8 5v4M16 5v4M5 12h4M15 12h4M12 15v4M8 19v4M16 19v4" /></svg>
                    </button>
                    <button onClick={() => fileInputRef.current?.click()} className="p-2.5 text-gray-500 hover:text-[#005BAC] rounded-2xl hover:bg-gray-50 transition-colors" title="Attach file">
                      <svg className="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48" /></svg>
                    </button>
                    <input ref={fileInputRef} type="file" accept=".pdf" onChange={handleFileSelect} className="hidden" multiple />
                    <button onClick={handleSendMessage} disabled={!inputMessage.trim() && selectedFiles.length === 0} className={`p-2.5 rounded-2xl transition-all ${(inputMessage.trim() || selectedFiles.length > 0) ? 'bg-[#005BAC] text-white hover:bg-[#004a8f] shadow-lg shadow-[#005BAC]/30' : 'bg-gray-100 text-gray-400 cursor-not-allowed'}`}>
                      <svg className="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z" /></svg>
                    </button>
                  </div>
                  <div className="flex justify-between text-xs text-gray-400 mt-1 px-1">
                    <span>📄 PDF • 🎤 Voice</span>
                    <span>🌐 {languages.find(l => l.code === language)?.label}</span>
                  </div>
                </div>
              </>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Callback Popup */}
      {showCallbackPopup && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-[100] p-4">
          <div className="bg-white rounded-2xl p-6 max-w-md w-full shadow-2xl">
            <div className="flex justify-between items-center mb-4">
              <h3 className="text-xl font-bold text-gray-800">📞 Request Callback</h3>
              <button onClick={() => setShowCallbackPopup(false)} className="p-2 hover:bg-gray-100 rounded-lg transition-colors">
                <svg className="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M18 6L6 18M6 6l12 12" /></svg>
              </button>
            </div>
            <p className="text-gray-600 text-sm mb-4">Our team will call you back shortly.</p>
            <div className="space-y-3">
              <input
                type="text"
                placeholder="Your Name *"
                value={callbackName}
                onChange={(e) => setCallbackName(e.target.value)}
                className="w-full p-3 border border-gray-300 rounded-xl focus:border-[#005BAC] focus:outline-none text-sm"
              />
              <input
                type="tel"
                placeholder="Phone Number *"
                value={callbackPhone}
                onChange={(e) => setCallbackPhone(e.target.value)}
                className="w-full p-3 border border-gray-300 rounded-xl focus:border-[#005BAC] focus:outline-none text-sm"
              />
              <textarea
                placeholder="Your message (optional)"
                value={callbackMessage}
                onChange={(e) => setCallbackMessage(e.target.value)}
                rows={3}
                className="w-full p-3 border border-gray-300 rounded-xl focus:border-[#005BAC] focus:outline-none text-sm resize-none"
              />
              <div className="text-xs text-gray-500 mt-1">
                📞 Or call us directly: <span className="font-bold">{TOLL_FREE_NUMBER}</span>
              </div>
              <div className="flex gap-3 mt-4">
                <button onClick={() => setShowCallbackPopup(false)} className="flex-1 p-3 bg-gray-100 rounded-xl text-gray-700 font-medium hover:bg-gray-200 transition-colors">
                  Cancel
                </button>
                <button onClick={handleCallbackSubmit} className="flex-1 p-3 bg-[#005BAC] text-white rounded-xl font-medium hover:bg-[#004a8f] transition-colors">
                  Request Callback
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Feedback Popup */}
      {showFeedbackPopup && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-[100] p-4">
          <div className="bg-white rounded-2xl p-6 max-w-md w-full shadow-2xl">
            <h3 className="text-xl font-bold text-gray-800 mb-2">Need Personal Assistance?</h3>
            <p className="text-gray-600 text-sm mb-4">Our team will contact you shortly.</p>
            <div className="space-y-3">
              <input
                type="text"
                placeholder="Your Name"
                value={userName}
                onChange={(e) => setUserName(e.target.value)}
                className="w-full p-3 border border-gray-300 rounded-xl focus:border-[#005BAC] focus:outline-none text-sm"
              />
              <input
                type="tel"
                placeholder="Phone Number"
                value={userPhone}
                onChange={(e) => setUserPhone(e.target.value)}
                className="w-full p-3 border border-gray-300 rounded-xl focus:border-[#005BAC] focus:outline-none text-sm"
              />
              <div className="text-xs text-gray-500 mt-1">
                📞 Or call us directly: <span className="font-bold">{TOLL_FREE_NUMBER}</span>
              </div>
              <div className="flex gap-3 mt-4">
                <button onClick={() => setShowFeedbackPopup(false)} className="flex-1 p-3 bg-gray-100 rounded-xl text-gray-700 font-medium hover:bg-gray-200 transition-colors">
                  Cancel
                </button>
                <button onClick={handleFeedbackSubmit} className="flex-1 p-3 bg-[#005BAC] text-white rounded-xl font-medium hover:bg-[#004a8f] transition-colors">
                  Submit & Get Help
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
};

export default ChatWidget;
