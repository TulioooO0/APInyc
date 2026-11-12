const express = require('express');
const rateLimit = require('express-rate-limit');
const { 
    processQuery, 
    handleBatchQuery, 
    getTables, 
    healthCheck 
} = require('../controllers/queryController');

const router = express.Router();

/**
 * Middleware de Rate Limiting:
 * Límite configurable por variables de entorno (por defecto: 100 peticiones / minuto)
 */
const windowMs = parseInt(process.env.RATE_LIMIT_WINDOW_MS, 10) || 60 * 1000;
const maxRequests = parseInt(process.env.RATE_LIMIT_MAX_REQUESTS, 10) || 100;

const queryLimiter = rateLimit({
  windowMs: windowMs,
  max: maxRequests,
  standardHeaders: true, // Retorna encabezados `RateLimit-*` de estándares modernos
  legacyHeaders: false,
  message: {
    success: false,
    error: `Límite de peticiones excedido (${maxRequests} peticiones por minuto). Por favor intenta más tarde.`
  }
});

/**
 * Middleware de validación para pregunta individual
 */
function validateQuestionInput(req, res, next) {
  const { question } = req.body;

  if (!question || typeof question !== 'string') {
    return res.status(400).json({
      success: false,
      error: 'El campo "question" es obligatorio y debe ser una cadena de texto.'
    });
  }

  const trimmed = question.trim();
  if (trimmed.length < 3) {
    return res.status(400).json({
      success: false,
      error: 'La pregunta debe contener al menos 3 caracteres significativos.'
    });
  }

  if (trimmed.length > 1000) {
    return res.status(400).json({
      success: false,
      error: 'La pregunta no puede superar los 1000 caracteres.'
    });
  }

  // Sanitizar espacios excesivos
  req.body.question = trimmed.replace(/\s+/g, ' ');
  next();
}

/**
 * Middleware de validación para lote de preguntas
 */
function validateBatchInput(req, res, next) {
  const { questions } = req.body;

  if (!questions || !Array.isArray(questions) || questions.length === 0) {
    return res.status(400).json({
      success: false,
      error: 'El campo "questions" es obligatorio y debe ser un arreglo no vacío de preguntas.'
    });
  }

  if (questions.length > 20) {
    return res.status(400).json({
      success: false,
      error: 'El lote no puede contener más de 20 preguntas por petición.'
    });
  }

  const sanitizedQuestions = [];
  for (let i = 0; i < questions.length; i++) {
    const q = questions[i];
    if (!q || typeof q !== 'string' || q.trim().length < 3) {
      return res.status(400).json({
        success: false,
        error: `La pregunta en la posición ${i} es inválida o tiene menos de 3 caracteres.`
      });
    }
    sanitizedQuestions.push(q.trim().replace(/\s+/g, ' '));
  }

  req.body.questions = sanitizedQuestions;
  next();
}

// Rutas del servicio asociadas a las funciones del controlador
router.post('/query', queryLimiter, validateQuestionInput, processQuery);
router.post('/query/batch', queryLimiter, validateBatchInput, handleBatchQuery);
router.get('/tables', getTables);
router.get('/health', healthCheck);

module.exports = router;