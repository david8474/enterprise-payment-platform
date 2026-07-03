// Package validator provides request validation using go-playground/validator.
// Centralises all validation rules; handlers call Validate() and receive
// a typed ValidationError they can directly convert to a ProblemDetail.
package validator

import (
	"fmt"
	"strings"

	"github.com/go-playground/validator/v10"
	"github.com/shopspring/decimal"
)

var validate *validator.Validate

func init() {
	validate = validator.New()

	// Register tag name function: use json tag name in error messages
	validate.RegisterTagNameFunc(func(fld any) string {
		// This requires reflect; simplified version uses field name
		return fmt.Sprintf("%v", fld)
	})

	// Custom validator: decimal_positive — amount must be a valid positive decimal
	_ = validate.RegisterValidation("decimal_positive", func(fl validator.FieldLevel) bool {
		d, err := decimal.NewFromString(fl.Field().String())
		if err != nil {
			return false
		}
		return d.IsPositive()
	})
}

// ValidationError holds the structured list of field violations.
type ValidationError struct {
	Violations []FieldViolation
}

// FieldViolation describes a single field validation failure.
type FieldViolation struct {
	Field   string `json:"field"`
	Message string `json:"message"`
}

func (e *ValidationError) Error() string {
	msgs := make([]string, len(e.Violations))
	for i, v := range e.Violations {
		msgs[i] = fmt.Sprintf("%s: %s", v.Field, v.Message)
	}
	return strings.Join(msgs, "; ")
}

// Validate runs struct validation and returns a *ValidationError if any
// rule is violated, or nil if the struct is valid.
func Validate(s any) *ValidationError {
	err := validate.Struct(s)
	if err == nil {
		return nil
	}

	var violations []FieldViolation
	for _, fe := range err.(validator.ValidationErrors) {
		violations = append(violations, FieldViolation{
			Field:   jsonFieldName(fe.Field()),
			Message: humanMessage(fe),
		})
	}
	return &ValidationError{Violations: violations}
}

func jsonFieldName(goField string) string {
	return strings.ToLower(goField[:1]) + goField[1:]
}

func humanMessage(fe validator.FieldError) string {
	switch fe.Tag() {
	case "required":
		return "field is required"
	case "uuid4":
		return "must be a valid UUID v4"
	case "len":
		return fmt.Sprintf("must be exactly %s characters", fe.Param())
	case "min":
		return fmt.Sprintf("must be at least %s characters", fe.Param())
	case "max":
		return fmt.Sprintf("must not exceed %s characters", fe.Param())
	case "oneof":
		return fmt.Sprintf("must be one of: %s", fe.Param())
	case "alpha":
		return "must contain only letters"
	case "decimal_positive":
		return "must be a positive decimal number (e.g. '99.99')"
	default:
		return fmt.Sprintf("failed validation: %s", fe.Tag())
	}
}
